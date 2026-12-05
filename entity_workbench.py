"""Versioned local identity review. Trial records, molecular identities and regimens have separate scopes.

The overlay never changes registry identifiers, source bytes or the underlying dossiers.
A catalogue association, an analyst assertion and a namesake have distinct evidence status.
"""
from __future__ import annotations

import datetime as dt
import hashlib
import itertools
import json
import re
import unicodedata
from collections import Counter, defaultdict

from biomedical_normalization.contract import HARD_FIELDS, identity_attribute_key

from store import Conflict,db,dump,now,uid
from run_evidence import stamp

VERSION="entity-review/2"
DDL=(
    """CREATE TABLE IF NOT EXISTS er_event(seq INTEGER PRIMARY KEY AUTOINCREMENT,id TEXT UNIQUE NOT NULL,at TEXT NOT NULL,
       op TEXT NOT NULL,left_id TEXT,right_id TEXT,decision TEXT,reason TEXT NOT NULL,previous_id TEXT,reverts TEXT,
       left_version TEXT,right_version TEXT)""",
    """CREATE TABLE IF NOT EXISTS er_proposal(id TEXT PRIMARY KEY,at TEXT NOT NULL,descriptor TEXT NOT NULL)""",
    """CREATE TABLE IF NOT EXISTS er_receipt(key TEXT PRIMARY KEY,signature TEXT NOT NULL,receipt TEXT NOT NULL)""",
    "CREATE INDEX IF NOT EXISTS er_pair ON er_event(left_id,right_id,seq)",
)
TYPES={"trial","product","component","regimen"}
MODALITIES={"drug","small_molecule","peptide","antibody","cell_therapy","biologic","combination","other","unknown"}
POLICY="Local corpus identity; worldwide novelty and company permissions require separate evidence."


def _digest(obj):
    return hashlib.sha256(dump(obj).encode()).hexdigest()


def _key(value):
    return " ".join(unicodedata.normalize("NFKC",value or "").casefold().split())


def _placebo(name):
    return bool(re.search(r"\bplacebo\b|\bплацебо\b|プラセボ|安慰剂|安慰劑",_key(name)))


def _text(x,k,n=200):
    if not isinstance(x,str) or not x.strip() or len(x)>n:
        raise ValueError("Недопустимое поле "+k)
    return x.strip()


def _date(value=None):
    return (stamp(value,day_end=True) if value else dt.datetime.now(dt.timezone.utc)).isoformat(timespec="microseconds")


def _lang(text):
    if re.search(r"[\u3040-\u30ff]",text):return "ja"
    if re.search(r"[\u4e00-\u9fff]",text):return "und-Hani"
    if re.fullmatch(r"[A-Za-z0-9 .+/():,_-]+",text):return "und-Latn"
    return "und"


def _aliases(values):
    out={}
    for v in values:
        if isinstance(v,str): lang,t=_lang(v),v
        elif isinstance(v,dict) and set(v)=={"language","text"}:
            lang,t=_text(v["language"],"language",20),_text(v["text"],"alias",180)
            if not re.fullmatch(r"[A-Za-z]{2,3}(?:-[A-Za-z0-9]{2,8})*",lang):
                raise ValueError("Неверная языковая метка")
        else: raise ValueError("Требуются текст и язык алиаса")
        if t and t.strip():out[(lang,_key(t))]=dict(language=lang,text=t.strip())
    return [out[k] for k in sorted(out)]


def init(c):
    for sql in DDL:c.execute(sql)


def setup():
    with db(True) as c:init(c)


def _record(key,kind,name,asset,observed,*,source=None,namespace=None,native_id=None,sponsor=None,
            aliases=(),modality="unknown",components=(),basis=None,scope=None,attributes=None):
    data=dict(id=key,kind=kind,name=name,asset_id=asset,aliases=_aliases(aliases),namespace=namespace,native_id=native_id,
              sponsor=sponsor,modality=modality,component_ids=list(components),scope=scope,attributes=attributes or {},
              source_refs=[source] if source else [],basis=basis or "source_observation",first_observed_at=observed)
    data["record_version"]=_digest({k:v for k,v in data.items() if k!="first_observed_at"})
    return data


def _type(r):
    return "product" if r["kind"] in ("product","component") else r["kind"]


def _public(r):
    return bool(r["source_refs"]) and r["basis"]!="operator_proposal"


def _same_assertion(left,right):
    if _type(left)!=_type(right):
        return "incompatible_types","Разные типы объектов",[],True
    kind=_type(left)
    hard_fields=[]
    for field in (*HARD_FIELDS, "schedule", "ratio"):
        lv=left["attributes"].get(field)
        rv=right["attributes"].get(field)
        if lv and rv and identity_attribute_key(field,lv)!=identity_attribute_key(field,rv):hard_fields.append(field)
    if kind=="regimen" and left["component_ids"] and right["component_ids"] and set(left["component_ids"])!=set(right["component_ids"]):
        hard_fields.append("component_ids")
    if kind=="product" and _public(left) and _public(right):
        lref=left["attributes"].get("verified_product_ref")
        rref=right["attributes"].get("verified_product_ref")
        if lref and rref and lref!=rref:
            hard_fields.append("curated_product_identity")
    if hard_fields:
        return "incompatible_product_scope","Конфликт идентифицирующих признаков",hard_fields,True
    same_ns=bool(left["namespace"] and _key(left["namespace"])==_key(right["namespace"]))
    same_id=bool(left["native_id"] and _key(left["native_id"])==_key(right["native_id"]))
    conflicts=bool(left["sponsor"] and right["sponsor"] and _key(left["sponsor"])!=_key(right["sponsor"]))
    if kind=="trial" and same_ns and _public(left) and _public(right) and left["native_id"] and right["native_id"] and not same_id:
        return "distinct_protocols","Различные номера исследований в одном реестре",["registry_namespace","native_id"],True
    if same_id and (not same_ns or conflicts):
        return "ambiguous_identifier","Код совпадает, область реестра или спонсор различаются",["native_id"],False
    if kind=="trial" and same_ns and same_id and _public(left) and _public(right):
        return "same_trial","Совпали проверяемый номер и пространство реестра",["registry_namespace","native_id"],False
    if kind=="product" and _public(left) and _public(right):
        lref=left.get("attributes",{}).get("verified_product_ref")
        rref=right.get("attributes",{}).get("verified_product_ref")
        if lref and rref and lref==rref:
            return "same_curated_product","Связь продукта проверена для этого протокола и исходной публикации",["verified_product_ref"],False
    ln={_key(v["text"]) for v in left["aliases"]}|{_key(left["name"])}
    rn={_key(v["text"]) for v in right["aliases"]}|{_key(right["name"])}
    matched=sorted((ln&rn)-{""})
    if matched:
        return "candidate_alias","Совпадающий алиас требует проверки области и структуры",matched[:8],False
    if same_id:return "candidate_code","Совпадающий номер не подтверждает идентичность продукта",["native_id"],False
    return "unresolved","Недостаточно проверяемых оснований",[],False


def _payload(raw):
    try:
        p=json.loads(raw)
    except (TypeError,ValueError,UnicodeError):
        return {}
    return p if isinstance(p,dict) else {}


def _source_records(c,at):
    """Select the immutable version known at the cutoff. Schema-compatible with old archives."""
    import discovery_ext as discovery
    from catalog import CATALOG
    first={}
    latest={}
    has_visits=c.execute("SELECT 1 FROM sqlite_master WHERE name='discovery_visit'").fetchone()
    last="COALESCE((SELECT MAX(v.at) FROM discovery_visit v WHERE v.observation_id=o.id AND v.at<=?),o.captured)" if has_visits else "o.captured"
    params=(at,at) if has_visits else (at,)
    query=f"""SELECT o.id,o.asset,o.source,o.url,o.hash,o.captured,s.body,{last} seen FROM observation o
              JOIN snapshot s USING(hash) WHERE o.captured<=? AND o.source IN ('ClinicalTrials.gov','PubMed') AND s.mime='application/json'
              ORDER BY seen,o.id"""
    for r in c.execute(query,params):
        key=(r["asset"],r["source"],r["url"])
        first[key]=min(first.get(key,r["captured"]),r["captured"])
        latest[key]=r
    records={}
    confirmed={}
    for key,r in latest.items():
        aid,src,url=key
        if src!="PubMed":continue
        pinned=discovery.PAPERS.get(aid)
        if not pinned or url!="https://pubmed.ncbi.nlm.nih.gov/"+pinned["pmid"]+"/" or hashlib.sha256(r["body"]).hexdigest()!=r["hash"]:
            continue
        p=_payload(r["body"])
        if not (p.get("schema")=="pubmed.bibliography.v1" and p.get("asset")==aid and p.get("nct")==pinned["nct"] and p.get("pmid")==pinned["pmid"] and
                (p.get("doi") or "").casefold()==pinned["doi"].casefold() and pinned["nct"] in p.get("trial_accessions",[])):
            continue
        nct=pinned["nct"]
        source=dict(id=r["id"],hash=r["hash"],url=url,locator="DataBankList/ClinicalTrials.gov",captured_at=r["captured"])
        rec=_record("trial:pmid:"+p["pmid"],"trial",nct+" · PMID "+p["pmid"],aid,first[key],
                    source=source,namespace="ClinicalTrials.gov",native_id=nct,basis="verified_trial_accession")
        records[rec["id"]]=rec
        if p.get("notices"):continue
        drug=CATALOG.get(aid) or discovery.EARLY_CASES.get(aid)
        if not drug:continue
        name=drug["name"];aliases=[v for v in (name,drug.get("brand"),drug.get("code")) if v]
        product_key="product:"+aid
        modality=drug.get("modality") or ("small_molecule" if aid=="capivasertib" else "antibody")
        rec=_record(product_key,"product",name,aid,first[key],source=dict(source,locator="PMID/DOI/NCT; curated product mapping"),
                    namespace="radar.reviewed_product",native_id=aid,aliases=aliases,modality=modality,
                    basis="curated_trial_publication",attributes={"verified_product_ref":product_key})
        records[product_key]=rec
        confirmed[(aid,nct)]=(product_key,{_key(a) for a in aliases},modality)
    for key,r in latest.items():
        aid,src,url=key
        if src!="ClinicalTrials.gov" or not re.fullmatch(r"https://clinicaltrials\.gov/study/NCT[0-9]{8}",url):
            continue
        if hashlib.sha256(r["body"]).hexdigest()!=r["hash"]:continue
        raw=_payload(r["body"])
        protocol=raw.get("protocolSection",{})
        ident=protocol.get("identificationModule",{})
        nct=ident.get("nctId")
        if nct!=url.rsplit("/",1)[-1]:continue
        sponsor=protocol.get("sponsorCollaboratorsModule",{}).get("leadSponsor",{}).get("name")
        source=dict(id=r["id"],hash=r["hash"],url=url,locator="/protocolSection/identificationModule/nctId",captured_at=r["captured"])
        tk="trial:ctgov:"+nct
        records[tk]=_record(tk,"trial",ident.get("briefTitle") or nct,aid,first[key],source=source,
                            namespace="ClinicalTrials.gov",native_id=nct,sponsor=sponsor)
        mod=protocol.get("armsInterventionsModule",{})
        by_name=defaultdict(list)
        occurrences=Counter((_key(iv["name"]),iv["type"]) for iv in mod.get("interventions",[])
                            if isinstance(iv,dict) and isinstance(iv.get("name"),str) and isinstance(iv.get("type"),str))
        for pos,iv in enumerate(mod.get("interventions",[])):
            if not isinstance(iv,dict) or not isinstance(iv.get("name"),str):continue
            name=iv["name"].strip()
            if not name or _placebo(name):continue
            typ=iv.get("type")
            if typ not in ("DRUG","BIOLOGICAL","COMBINATION_PRODUCT","GENETIC"):continue
            k="component:"+nct+":"+_digest([_key(name),typ])[:16]
            # Preserve every occurrence. Duplicate labels cannot establish one arm member.
            if occurrences[(_key(name),typ)]>1:k+=f":row{pos}"
            att={}
            modality={"BIOLOGICAL":"biologic","COMBINATION_PRODUCT":"combination","GENETIC":"biologic"}.get(typ,"drug")
            link=confirmed.get((aid,nct))
            if link and _key(name) in link[1]:
                att["verified_product_ref"]=link[0];modality=link[2]
            ix=dict(source,locator=f"/protocolSection/armsInterventionsModule/interventions/{pos}")
            aliases=[v for v in iv.get("otherNames",[]) if isinstance(v,str)]
            records[k]=_record(k,"component",name,aid,r["captured"],source=ix,namespace="CTgov.study_intervention",
                               native_id=None,sponsor=sponsor,aliases=aliases,modality=modality,attributes=att,scope=nct)
            by_name[_key(name)].append(k)
        # Multiple arms or several listed drugs alone do not establish combination use.
        for pos,arm in enumerate(mod.get("armGroups",[])):
            drugs=arm.get("interventionNames",[]) if isinstance(arm,dict) else []
            if not isinstance(drugs,list):continue
            names=[_key(re.sub(r"^[^:]+:\s*","",x)) for x in drugs if isinstance(x,str)]
            names=[name for name in names if not _placebo(name)]
            components=[by_name[n][0] for n in names if len(by_name[n])==1]
            if len(set(components))<2 or len(components)!=len(set(names)):continue
            label=arm.get("label") or f"arm {pos+1}"
            k="regimen:"+nct+":"+_digest([label,components])[:16]
            records[k]=_record(k,"regimen",label,aid,r["captured"],source=dict(source,locator=f"/protocolSection/armsInterventionsModule/armGroups/{pos}"),
                               modality="combination",components=sorted(set(components)),scope=nct,basis="registry_arm_association")
    return records


def _records(c,at):
    records=_source_records(c,at)
    if c.execute("SELECT 1 FROM sqlite_master WHERE name='er_proposal'").fetchone():
        for r in c.execute("SELECT descriptor FROM er_proposal WHERE at<=? ORDER BY id",(at,)):
            obj=json.loads(r[0]);records[obj["id"]]=obj
    return records


def _events(c,at):
    if not c.execute("SELECT 1 FROM sqlite_master WHERE name='er_event'").fetchone():return []
    return [dict(r) for r in c.execute("SELECT * FROM er_event WHERE at<=? ORDER BY seq",(at,))]


def _edge(a,b):
    if a==b:raise ValueError("Нужны два различных объекта")
    return tuple(sorted((a,b)))


def _active(events,records):
    latest={}
    for e in events:
        if e["op"]!="propose":
            pair=(e["left_id"],e["right_id"])
            latest[pair]=dict(e,active_version=bool(pair[0] in records and pair[1] in records and
                records[pair[0]]["record_version"]==e["left_version"] and records[pair[1]]["record_version"]==e["right_version"]))
    return latest


def _possible(records):
    buckets=defaultdict(list)
    for id,r in records.items():
        k=_type(r)
        if r["native_id"]:buckets[(k,"native",_key(r["native_id"]))].append(id)
        ref=r["attributes"].get("verified_product_ref")
        if ref:buckets[(k,"grounded",ref)].append(id)
        for alias in {_key(x["text"]) for x in r["aliases"]}|{_key(r["name"])}:
            if alias:buckets[(k,"alias",alias)].append(id)
    possible=set()
    for ids in buckets.values():
        # Large homonym groups are unresolved. Keep span links for locating them,
        # without materializing an all-pairs ambiguity matrix.
        seq=sorted(set(ids))
        pairs=itertools.combinations(seq,2) if len(seq)<=48 else zip(seq,seq[1:])
        possible.update(pairs)
    return possible


def _clusters(records,events):
    active=_active(events,records)
    parent={k:k for k in records}
    members={k:{k} for k in records}
    def root(k):
        while parent[k]!=k:
            parent[k]=parent[parent[k]];k=parent[k]
        return k
    negatives={pair for pair,e in active.items() if e["active_version"] and e["decision"] in ("decline","split")}
    candidates=[]
    possible=_possible(records) | {p for p in active if p[0] in records and p[1] in records}
    for l,r in possible:
        verdict=_same_assertion(records[l],records[r])
        e=active.get((l,r))
        if verdict[0] in ("same_trial","same_curated_product"):
            candidates.append((0,0,l,r))
        elif e and e["active_version"] and e["decision"]=="confirm" and not verdict[3]:
            candidates.append((1,-e["seq"],l,r))
    rejected=set()
    for _,__,l,r in sorted(candidates):
        a,b=root(l),root(r)
        if a==b:continue
        # A local "split" must also cut indirect paths. Distinct official
        # protocols can never be joined through a third unverified alias.
        conflict=any((_edge(i,j) in negatives or _same_assertion(records[i],records[j])[3]) for i in members[a] for j in members[b])
        if conflict:
            rejected.add((l,r));continue
        low,high=sorted((a,b))
        parent[high]=low
        members[low]|=members.pop(high)
    return {i:root(i) for i in records},active,rejected,possible


def _pair_view(l,r,records,groups,active,rejected):
    p=_edge(l,r)
    relation,reason,basis,hard=_same_assertion(records[l],records[r])
    e=active.get(p)
    return dict(left_id=l,right_id=r,relation=relation,reason=reason,basis=basis,hard_conflict=hard,
                state=(e["decision"] if e["active_version"] else "stale") if e else "unreviewed",
                effective="linked" if groups[l]==groups[r] else "separate",review_id=e["id"] if e else None,
                requires_review=p in rejected or bool(e and not e["active_version"]) or ((not e or e["decision"]=="unreviewed")
                                 and (relation=="unresolved" or relation.startswith(("ambiguous","candidate")))),
                scope="local_identity_overlay")


def _revision(events):
    return events[-1]["seq"] if events else 0


def _state(c,at):
    recs=_records(c,at);events=_events(c,at)
    return recs,events,*_clusters(recs,events)


def _check_keys(params,allowed):
    if not isinstance(params,dict) or set(params)-set(allowed):
        raise ValueError("Неизвестные поля операции идентификации")


def list_entities(params=None):
    params=params or {}
    _check_keys(params,("asset_id","as_of","limit"))
    limit=params.get("limit",150)
    if type(limit) is not int or not 1<=limit<=500:raise ValueError("Лимит 1–500")
    at=_date(params.get("as_of"))
    with db() as c:
        c.execute("BEGIN")
        records,events,groups,active,rejected,possible=_state(c,at)
    aid=params.get("asset_id")
    filtered=[r for r in records.values() if not aid or r["asset_id"]==aid]
    selected=sorted(filtered,key=lambda r:({"product":0,"component":1,"trial":2,"regimen":3}[r["kind"]],r["id"]))[:limit]
    visible={r["id"] for r in selected}
    pairs=[_pair_view(l,r,records,groups,active,rejected) for l,r in sorted(possible) if l in visible and r in visible]
    counts={kind:len({groups[r["id"]] for r in filtered if _type(r)==kind}) for kind in ("trial","product","regimen")}
    known=_known_groups(records,groups,active)
    represented={groups[r["id"]] for r in filtered if _type(r)=="product"}
    return dict(revision=_revision(events),records=[dict(r,group=groups[r["id"]]) for r in selected],pairs=pairs[:500],
                history=[e for e in reversed(events) if not aid or e["left_id"] in visible or e["right_id"] in visible][:100],
                counts=dict(counts,source_or_proposed_records=len(filtered),candidate_product_groups=counts["product"],
                            confirmed_local_products=len(represented&known),unresolved_product_groups=len(represented-known),
                            basis="local_record_groups_including_unresolved"),
                has_more=len(filtered)>limit,as_of=at,world_novelty="unknown",policy_version=VERSION)


def compare(params):
    _check_keys(params,("left_id","right_id","as_of"))
    with db() as c:
        c.execute("BEGIN")
        records,events,groups,active,rejected,_=_state(c,_date(params.get("as_of")))
    l,r=_edge(_text(params.get("left_id"),"left_id"),_text(params.get("right_id"),"right_id"))
    if l not in records or r not in records:raise KeyError("Запись отсутствует в срезе")
    view=_pair_view(l,r,records,groups,active,rejected)
    return dict(view,left=records[l],right=records[r],current_review=active.get((l,r)),revision=_revision(events))


def _proposal(obj,records,at):
    _check_keys(obj,("kind","name","asset_id","aliases","namespace","native_id","sponsor","modality","component_ids","scope","attributes","source_ids"))
    kind=obj.get("kind")
    if kind not in TYPES:raise ValueError("Недопустимый тип сущности")
    name=_text(obj.get("name"),"name")
    aid=_text(obj.get("asset_id"),"asset_id")
    aliases=obj.get("aliases",[])
    ids=obj.get("component_ids",[])
    if not isinstance(aliases,list) or len(aliases)>40:raise ValueError("Не более 40 алиасов")
    if not isinstance(ids,list) or len(ids)>16 or any(not isinstance(i,str) or i not in records or _type(records[i])!="product" for i in ids):
        raise ValueError("Некорректные ссылки компонентов")
    if len(set(ids))!=len(ids) or (kind!="regimen" and ids):raise ValueError("Некорректный состав режима")
    if kind=="regimen" and len(ids)<2:raise ValueError("Для режима укажите не менее двух отдельных компонентов")
    attributes=obj.get("attributes",{})
    _check_keys(attributes,(*HARD_FIELDS,"schedule","ratio"))
    attr={key:_text(val,key) for key,val in attributes.items()}
    modality=obj.get("modality","unknown")
    if modality not in MODALITIES:raise ValueError("Неизвестный класс продукта")
    kw={k:_text(obj[k],k) for k in ("namespace","native_id","sponsor","scope") if obj.get(k)}
    prop=_record("operator:"+uid(),kind,name,aid,at,aliases=aliases,components=ids,attributes=attr,
                 modality=modality,basis="operator_proposal",**kw)
    source_ids=obj.get("source_ids",[])
    if not isinstance(source_ids,list) or len(source_ids)>8 or any(not isinstance(i,str) for i in source_ids):
        raise ValueError("Некорректные ссылки источников")
    refs={s["id"]:s for r in records.values() if r["asset_id"]==aid for s in r["source_refs"]}
    if not set(source_ids)<=refs.keys():raise ValueError("Источник отсутствует у выбранного досье")
    prop["source_refs"]=[dict(refs[i],relation="analyst_cited_context") for i in sorted(set(source_ids))]
    prop["record_version"]=_digest({k:v for k,v in prop.items() if k not in ("record_version","first_observed_at")})
    return prop


def _mutate(op,params):
    fields={"request_id","previous_revision","reason"}|({"descriptor"} if op=="propose" else {"review_id"} if op=="revert" else {"left_id","right_id","decision"})
    _check_keys(params,fields)
    key=_text(params.get("request_id"),"request_id",150)
    previous=params.get("previous_revision")
    if type(previous) is not int or previous<0:raise ValueError("Требуется previous_revision")
    reason=_text(params.get("reason"),"reason",1500)
    sig=_digest([op,params])
    with db(True) as c:
        init(c)
        receipt=c.execute("SELECT * FROM er_receipt WHERE key=?",(key,)).fetchone()
        if receipt:
            if receipt["signature"]!=sig:raise Conflict("Ключ повтора привязан к другой операции")
            return json.loads(receipt["receipt"])
        at=_date()
        records,events,groups,active,rejected,_=_state(c,at)
        if previous!=_revision(events):raise Conflict("Реестр изменился; обновите редакцию")
        rid=uid();prev=undo=lv=rv=right=None
        if op=="propose":
            record=_proposal(params.get("descriptor"),records,at)
            if not c.execute("SELECT 1 FROM asset WHERE id=?",(record["asset_id"],)).fetchone():
                raise KeyError("Досье предложения не найдено")
            left=record["id"];decision="proposed"
            c.execute("INSERT INTO er_proposal VALUES(?,?,?)",(left,at,dump(record)))
        else:
            if op=="revert":
                undo=_text(params.get("review_id"),"review_id")
                old=next((e for e in events if e["id"]==undo and e["op"]!="propose"),None)
                if old is None:raise KeyError("Редакция связи не найдена")
                left,right=old["left_id"],old["right_id"]
                pair=left,right;current=active.get(pair)
                if not current or current["id"]!=undo:raise Conflict("Отменить можно только текущую редакцию пары")
                parent=next((e for e in events if e["id"]==old["previous_id"]),None)
                decision=parent["decision"] if parent else "unreviewed"
                # A revert restores original versions, never silently re-asserts an
                # obsolete conclusion against changed source content.
                lv=(parent or old)["left_version"];rv=(parent or old)["right_version"]
            else:
                pair=_edge(_text(params.get("left_id"),"left_id"),_text(params.get("right_id"),"right_id"))
                left,right=pair
                if left not in records or right not in records:raise KeyError("Объект не найден")
                decision=params.get("decision")
                if decision not in ("confirm","decline","split"):raise ValueError("Неизвестное решение по паре")
                relation,_,_,hard=_same_assertion(records[left],records[right])
                if decision=="confirm" and hard:raise ValueError("Подтверждение несовместимо с типом или идентификатором")
                if decision=="split" and groups[left]!=groups[right] and not active.get(pair):
                    raise Conflict("У пары нет связи для разделения")
                lv=records[left]["record_version"];rv=records[right]["record_version"]
            prev=active.get(pair,{}).get("id")
        c.execute("""INSERT INTO er_event(id,at,op,left_id,right_id,decision,reason,previous_id,reverts,left_version,right_version)
                     VALUES(?,?,?,?,?,?,?,?,?,?,?)""",(rid,at,op,left,right,decision,reason,prev,undo,lv,rv))
        rev=c.execute("SELECT seq FROM er_event WHERE id=?",(rid,)).fetchone()[0]
        result=dict(review_id=rid,revision=rev,state=decision,entity_id=left if op=="propose" else None,
                    provenance="attributed_local_operator",reverts=undo)
        c.execute("INSERT INTO er_receipt VALUES(?,?,?)",(key,sig,dump(result)))
        return result


def propose(params):
    return _mutate("propose",params)


def review(params):
    return _mutate("review",params)


def revert(params):
    return _mutate("revert",params)


def _known_groups(records,groups,active):
    anchored={groups[k] for k,r in records.items() if _type(r)=="product" and _public(r)}
    reviewed={groups[p[0]] for p,e in active.items() if e["active_version"] and e["decision"]=="confirm"
              and p[0] in groups and p[1] in groups and groups[p[0]]==groups[p[1]]}
    curated={groups[k] for k,r in records.items() if r["kind"]=="product" and r["basis"]=="curated_trial_publication"}
    return curated | (anchored & reviewed)


def _baseline(c,start):
    records,_,groups,active,_,_=_state(c,start)
    known=_known_groups(records,groups,active)
    return records,{key for key,group in groups.items() if group in known}


def _novelty(item,old,old_known_ids,recs,groups,known,own_capacity):
    typ=_type(item)
    policy=dict(world_novelty="unknown",competitive_monitoring=True,own_capacity=own_capacity,
                feasible_review_routes=["licensing_review","partnership_review"]+
                ([] if own_capacity=="blocked" else ["own_manufacturing_review"]),
                own_manufacturing="blocked_under_declared_assumption" if own_capacity=="blocked" else "requires_qualification",
                comparator_scope="local_archive_and_attributed_review",entity_id=item["id"],
                bases=[r["id"] for r in item["source_refs"]],operator_assertion=item["basis"]=="operator_proposal")
    if typ=="trial":
        return dict(policy,classification="trial_event",regimen_events=0,new_molecules_local=0,unresolved_components=[])
    if typ=="regimen":
        ids=item["component_ids"]
        established=[k for k in ids if k in groups and groups[k] in known]
        unresolved=[k for k in ids if k not in established]
        old_roots={groups[k] for k in old_known_ids if k in groups}
        prior_mentions={groups[k] for k in old if k in groups}
        if not ids or unresolved:
            return dict(policy,classification="regimen_components_require_review",regimen_events=0 if item["id"] in old else 1,
                        new_molecules_local=None,unresolved_components=unresolved)
        roots={groups[k] for k in established}
        diff=roots-old_roots
        uncertain_prior=diff & prior_mentions
        return dict(policy,classification="regimen_of_known_components" if not diff else "regimen_with_newly_resolved_local_components",
                    regimen_events=0 if item["id"] in old else 1,new_molecules_local=None if uncertain_prior else len(diff),
                    unresolved_components=[],baseline_identity_unresolved=sorted(uncertain_prior),
                    distinct_local_components=len(roots),component_ids=ids)
    if groups[item["id"]] not in known:
        return dict(policy,classification="component_identity_requires_review",regimen_events=0,new_molecules_local=None,
                    unresolved_components=[item["id"]])
    represented=any(k in groups and groups[k]==groups[item["id"]] for k in old_known_ids)
    previously_ambiguous=not represented and any(k in groups and groups[k]==groups[item["id"]] for k in old)
    classification="known_local_product" if represented else ("prior_identity_unresolved" if previously_ambiguous else "first_identified_in_local_comparison")
    return dict(policy,classification=classification,regimen_events=0,
                new_molecules_local=0 if represented else None if previously_ambiguous else 1,unresolved_components=[])


def novelty(params):
    _check_keys(params,("entity_id","before","as_of","own_capacity"))
    at=_date(params.get("as_of"))
    if not params.get("before"):raise ValueError("Для сравнения нужна дата исходного среза")
    before=_date(params["before"])
    if before>=at:raise ValueError("Первый срез должен предшествовать второму")
    cap=params.get("own_capacity","unknown")
    if cap not in ("available","blocked","unknown"):raise ValueError("Неизвестное состояние мощности")
    eid=_text(params.get("entity_id"),"entity_id")
    with db() as c:
        c.execute("BEGIN")
        old,old_known=_baseline(c,before)
        recs,events,groups,active,_,_=_state(c,at)
        if eid not in recs:raise KeyError("Объект не найден")
        return dict(_novelty(recs[eid],old,old_known,recs,groups,_known_groups(recs,groups,active),cap),before=before,as_of=at,revision=_revision(events))


def issue_projection(c,before,after,filters=None):
    """Deduplicate locally identified component/product groups per issue, retaining each distinct trial/event."""
    start,end=_date(before),_date(after)
    if start>=end:raise ValueError("Первый срез должен предшествовать второму")
    old,old_known=_baseline(c,start)
    records,events,groups,active,rejected,_=_state(c,end)
    touched=[r for k,r in records.items() if k not in old or r["record_version"]!=old[k]["record_version"]]
    visible=set(records)
    selected={k:v for k,v in (filters or {}).items() if k not in ("before","after")}
    if selected:
        import discovery_ext as discovery
        discovery._validate_query(selected)
        source_records,_=discovery._records(c,stamp(end))
        source_ids={r["observation_id"] for r in source_records if discovery._matches(r,selected)}
        visible={k for k,r in records.items() if any(s["id"] in source_ids for s in r["source_refs"])}
        touched=[r for r in touched if r["id"] in visible]
    known=_known_groups(records,groups,active)
    unresolved_regimens=set()
    proposed_regimens=set()
    changes=sorted(touched,key=lambda r:r["id"])
    products=set();regimens=set();trials=set();unresolved=set()
    details=[]
    for r in changes:
        x=_novelty(r,old,old_known,records,groups,known,"unknown")
        key=groups[r["id"]]
        if _type(r)=="trial":trials.add(key)
        elif _type(r)=="product":
            if x["new_molecules_local"]==1:products.add(key)
            elif x["new_molecules_local"] is None:unresolved.add(key)
        elif x["regimen_events"]:
            if r["basis"]=="operator_proposal":proposed_regimens.add(key)
            else:regimens.add(key)
            if x["unresolved_components"]:unresolved_regimens.add(key)
        details.append(dict(id=r["id"],group=key,asset_id=r["asset_id"],kind=r["kind"],classification=x["classification"],
                            modality=r["modality"],world_novelty="unknown",sources=r["source_refs"]))
    review_events=[{"review_id":e["id"],"at":e["at"],"left_id":e["left_id"],"right_id":e["right_id"],
                    "action":e["op"],"state":e["decision"]} for e in events if start<e["at"]<=end and e["op"]!="propose"]
    if selected:
        review_events=[e for e in review_events if e["left_id"] in visible or e["right_id"] in visible]
    return dict(before=start,after=end,new_local_product_identities=len(products),distinct_trial_events=len(trials),
                trial_event_basis="distinct_trial_records_touched",local_review_changes=review_events,
                regimen_events=len(regimens),operator_proposed_regimens=len(proposed_regimens),unresolved_regimens=len(unresolved_regimens),
                unresolved_product_groups=len(unresolved),changed=details,
                revision=_revision(events),conflicting_links=len(rejected),world_novelty="unknown",basis=POLICY)
