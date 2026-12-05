"""Finite-frame, probability-sampled quality audits of historical registry screening."""
from collections import Counter
import hashlib
import json
from math import sqrt
import re
import secrets

from discovery_ext import CTG, NCT, _instant, _records, decision_issue
from store import db, dump, now

STRATA = ("selected", "rejected")
DECISIONS = ("relevant", "irrelevant", "unresolved")
ROLES = ("screen", "adjudication")
SHA = re.compile(r"[a-f0-9]{64}")
ASSIGNEE = re.compile(r"[a-z0-9][a-z0-9._-]{1,63}")
DESIGN = "stratified_srswor_sha256_fisher_yates_v1"


def digest(value):
    return hashlib.sha256(dump(value).encode()).hexdigest()


def fields(data, required, optional=()):
    if not isinstance(data, dict) or set(data)-set(required)-set(optional) or set(required)-set(data):
        raise ValueError("Неполный или неизвестный набор полей")
    return data


def text(s, limit=1200):
    if not isinstance(s, str) or not s.strip() or len(s)>limit:
        raise ValueError("Нужен непустой текст допустимой длины")
    return s.strip()


def init(c):
    c.execute("""CREATE TABLE IF NOT EXISTS screening_audit(
        id TEXT PRIMARY KEY, created TEXT NOT NULL, payload TEXT NOT NULL)""")
    c.execute("""CREATE TABLE IF NOT EXISTS screening_judgment(
        audit_id TEXT NOT NULL REFERENCES screening_audit, record_id TEXT NOT NULL, role TEXT NOT NULL,
        submitted TEXT NOT NULL, payload TEXT NOT NULL, PRIMARY KEY(audit_id,record_id,role))""")
    for table in ("screening_audit","screening_judgment"):
        for action in ("UPDATE","DELETE"):
            c.execute(f"""CREATE TRIGGER IF NOT EXISTS {table}_block_{action} BEFORE {action} ON {table}
                          BEGIN SELECT RAISE(ABORT,'frozen screening audit'); END""")


def freeze_frame(c, before, after, filters):
    if not isinstance(filters, dict) or set(filters)&{"before","after"}:
        raise ValueError("Некорректный фильтр выпуска")
    if _instant(after)>_instant(now()):
        raise ValueError("Для аудита нужен состоявшийся архивный срез")
    issue = decision_issue(c, dict(filters, before=before, after=after))
    catalog, _ = _records(c, _instant(issue["after"]))
    registry = {r["id"]:r for r in catalog if r["source"] == CTG}
    frame, outside, seen = [], Counter(), set()
    for stratum in STRATA:
        for entry in issue[stratum]:
            rid = entry["id"]
            if not NCT.fullmatch(rid):
                outside[stratum] += 1
                continue
            if rid in seen or rid not in registry:
                raise ValueError("Повтор или отсутствие версии записи в архиве выпуска")
            seen.add(rid)
            r = registry[rid]
            frame.append(dict(record_id=rid, stratum=stratum, name=r["title"], url=r["url"], source_ref=r["provenance"],
                              disposition=entry.get("disposition",entry.get("reason")), asset=r["asset"]))
    frame.sort(key=lambda r:r["record_id"])
    receipts = {}
    for row in frame:
        pins=[]
        for rid,kind,finished,state,config_txt,result_txt in c.execute(
                """SELECT r.id,r.kind,r.finished,r.status,r.config,r.result FROM members m JOIN run r ON r.id=m.run_id
                   WHERE m.snapshot_id=? AND r.finished IS NOT NULL ORDER BY r.finished,r.id""",
                (row["source_ref"]["observation_id"],)):
            if _instant(finished)>_instant(issue["after"]):
                continue
            config,result=json.loads(config_txt),json.loads(result_txt or "{}")
            query=result.get("query") or config.get("query") or config
            receipts[rid]=dict(id=rid,kind=kind,finished=finished,state=state,query=query)
            pins.append(rid)
        row["acquisition_receipt_ids"]=pins
    context = dict(before=issue["before"], after=issue["after"], filters=filters, issue_totals=issue["summary"],
                   selection_basis=issue["selection_basis"], excluded_non_registry=dict(outside),
                   unit="one_registry_trial_family_in_the_archived_issue_disposition_log",
                   issue_receipt_sha256=digest(issue),acquisition_receipts=list(receipts.values()),
                   query_coverage=issue["coverage"], scope="archived_issue_only", external_registry_denominator=None)
    return frame, context


def _draw(ids, n, seed, stratum, frame_hash):
    """Fisher–Yates using unbiased range reduction over a versioned deterministic draw stream."""
    pool = sorted(ids)
    counter = 0
    for i in range(n):
        width = len(pool)-i
        limit = (1 << 256) - (1 << 256) % width
        while True:
            x = int(digest([DESIGN, seed, frame_hash, stratum, counter]), 16)
            counter += 1
            if x < limit:
                break
        j = i + x % width
        pool[i], pool[j] = pool[j], pool[i]
    return pool[:n]


def design_sample(frame, sizes, seed, frame_hash):
    fields(sizes, STRATA)
    ids = {s:[] for s in STRATA}
    for r in frame:
        ids[r["stratum"]].append(r["record_id"])
    all_ids = ids["selected"]+ids["rejected"]
    if len(set(all_ids)) != len(all_ids):
        raise ValueError("Дублирование записи в основе выборки")
    strata, sample = {}, []
    for name in STRATA:
        N, n = len(ids[name]), sizes[name]
        if type(n) is not int or not 0 <= n <= N:
            raise ValueError(f"{name}: размер выборки должен быть целым от 0 до {N}")
        pi = n/N if N else None
        strata[name] = dict(N=N, n=n, inclusion_probability=pi, probability_fraction=[n,N] if N else None,
                            weight=N/n if n else None)
        for rid in _draw(ids[name],n,seed,name,frame_hash):
            sample.append(dict(record_id=rid, stratum=name, probability_fraction=[n,N], weight=N/n))
    return strata,sample


def _ratio_bounds(tp, fn):
    a,b = tp
    c,d = fn
    if b+d == 0:
        return dict(lower=None,upper=None,denominator_may_be_zero=True)
    lo = a/(a+d) if a+d else 1.0
    hi = b/(b+c) if b+c else 0.0
    return dict(lower=lo, upper=hi, denominator_may_be_zero=a+c == 0)


def estimates(frame, strata, sample, decisions):
    """Design estimates use independent adjudicated labels. Unreviewed and unresolved stay unknown."""
    lookup = {r["record_id"]:r["stratum"] for r in frame}
    draws = {r["record_id"]:r for r in sample}
    if len(lookup)!=len(frame) or len(draws)!=len(sample) or set(decisions)-set(draws):
        raise ValueError("Повтор, ответ вне выборки или неверная основа")
    fields(strata,STRATA)
    for s in STRATA:
        plan=strata[s]
        N,n=plan["N"],plan["n"]
        if (type(N) is not int or type(n) is not int or not 0<=n<=N or
                plan["probability_fraction"]!=([n,N] if N else None) or
                plan["inclusion_probability"]!=(n/N if N else None) or plan["weight"]!=(N/n if n else None)):
            raise ValueError("Страта и её вероятностные веса расходятся")
    observed = {s:Counter() for s in STRATA}
    for rid,row in draws.items():
        s = row["stratum"]
        if s not in STRATA or lookup.get(rid)!=s:
            raise ValueError("Страта метки не совпадает с закреплённой основой")
        N,n = strata[s]["N"],strata[s]["n"]
        if n<=0 or row["probability_fraction"]!=[n,N] or row["weight"]!=N/n:
            raise ValueError("Ошибочная вероятность включения или вес страты")
        value = decisions.get(rid, "pending")
        if value not in (*DECISIONS,"pending"):
            raise ValueError("Неизвестная метка")
        observed[s][value] += 1
    counts, bounds, states = {}, {}, {}
    variances = {}
    for s in STRATA:
        N,n = strata[s]["N"],strata[s]["n"]
        counted=observed[s]
        if N!=sum(v==s for v in lookup.values()) or n!=sum(counted.values()):
            raise ValueError("Размер страты или выборки расходится с закреплённым списком")
        yes,no = counted["relevant"],counted["irrelevant"]
        bounds[s]=[yes,N-no]
        state = ("empty_stratum" if N==0 else "no_sampling_support" if n==0 else
                 "incomplete_adjudication" if yes+no<n else "census" if n==N else "sample_complete")
        states[s]=state
        point = 0 if N==0 else N*yes/n if n and yes+no==n else None
        counts[s] = dict(estimate=point, state=state, adjudicated_relevant=yes, adjudicated_irrelevant=no,
                         unresolved=counted["unresolved"], pending=counted["pending"], bounds=bounds[s])
        var = None
        if n==N and point is not None:
            var=0.0
        elif n>1 and point is not None:
            p = yes/n
            var = N**2*(1-n/N)*p*(1-p)/(n-1)
        variances[s]=var
        counts[s]["sampling_se"]=None if var is None else sqrt(var)
    a,b=counts["selected"]["estimate"],counts["rejected"]["estimate"]
    Ns=strata["selected"]["N"]
    ratio = None if a is None or b is None or a+b==0 else a/(a+b)
    reason = ("zero_support" if "no_sampling_support" in states.values() else
              "incomplete_or_unresolved" if "incomplete_adjudication" in states.values() else
              "zero_estimated_relevant_denominator" if ratio is None else "estimated_on_frozen_frame")
    var_a,var_b=variances["selected"],variances["rejected"]
    se_ratio=(sqrt(b*b*var_a+a*a*var_b)/(a+b)**2
              if ratio is not None and var_a is not None and var_b is not None else None)
    return dict(totals={"true_positive":counts["selected"],"false_negative":counts["rejected"]},
                precision=dict(estimate=None if not Ns or a is None else a/Ns,
                               bounds=[x/Ns for x in bounds["selected"]] if Ns else [None,None],
                               sampling_se=None if not Ns or var_a is None else sqrt(var_a)/Ns),
                recall=dict(estimate=ratio, state=reason, bounds=_ratio_bounds(bounds["selected"],bounds["rejected"]),
                            sampling_se=se_ratio, se_method="first_order_linearization_stratified_srswor",
                            estimator="ratio_of_two_Horvitz_Thompson_totals", finite_sample_bias_possible=True),
                method=dict(totals="Horvitz_Thompson", bounds="sharp_finite_frame_all_completions",
                            variance="binary_sample_variance_with_finite_population_correction",
                            uncertainty_scope="sampling_only_excludes_label_error_nonresponse_and_source_coverage",
                            inference_requires="precommitted_seed_and_sample_design_independent_of_labels",
                            sampling_interval=None, population_outside_frame=None,
                            references=["SA-03 / AUDIT.md","https://online.stat.psu.edu/stat506/Lesson06",
                                        "https://online.stat.psu.edu/stat506/Lesson04"]))


def _read(c, aid):
    row=c.execute("SELECT payload FROM screening_audit WHERE id=?",(text(aid,80),)).fetchone()
    if not row:
        raise ValueError("Аудит не найден")
    return json.loads(row[0])


def _judgments(c, aid):
    return {(r[0],r[1]):dict(json.loads(r[3]),submitted=r[2]) for r in c.execute(
        "SELECT record_id,role,submitted,payload FROM screening_judgment WHERE audit_id=? ORDER BY record_id,role",(aid,))}


def _status(c, a):
    judgments=_judgments(c,a["id"])
    final={rid:row["decision"] for (rid,role),row in judgments.items() if role=="adjudication"}
    return dict(a, judgments=list(judgments.values()),
                progress=dict(sampled=len(a["sample"]),screened=sum(role=="screen" for _,role in judgments),
                              adjudicated=len(final),unresolved=sum(d=="unresolved" for d in final.values())),
                estimates=estimates(a["frame"],a["design"]["strata"],a["sample"],final))


def create(c, p):
    fields(p, ("before","after","sample_sizes","rubric","screen_assignee","adjudicator"), ("filters","seed"))
    if not all(isinstance(p[key],str) and ASSIGNEE.fullmatch(p[key]) for key in ("screen_assignee","adjudicator")):
        raise ValueError("Для исполнителей нужны две различные локальные ролевые метки")
    if p["screen_assignee"]==p["adjudicator"]:
        raise ValueError("Требуются отдельные исполнитель и арбитр")
    rubric=text(p["rubric"],2200)
    frame,context=freeze_frame(c,p["before"],p["after"],p.get("filters",{}))
    fhash=digest([frame,context])
    requested=text(p["seed"],200) if "seed" in p else None
    aid="scr-"+digest([fhash,DESIGN,p["sample_sizes"],requested,rubric,p["screen_assignee"],p["adjudicator"]])[:32]
    if c.execute("SELECT 1 FROM screening_audit WHERE id=?",(aid,)).fetchone():
        return _status(c,_read(c,aid))
    seed=requested if requested is not None else secrets.token_hex(32)
    strata,sample=design_sample(frame,p["sample_sizes"],seed,fhash)
    design=dict(method=DESIGN,seed=seed,seed_source="operator_declared" if "seed" in p else "server_os_random",
                strata=strata,sampling_unit="distinct_registry_id",without_replacement=True)
    a=dict(id=aid,created=now(),frame_sha256=fhash,frame=frame,context=context,design=design,sample=sample,rubric=rubric,
           screen_assignee=p["screen_assignee"],adjudicator=p["adjudicator"],
           provenance="operator_transcribed_reviewer_evidence; external_attestation_and_person_identity_not_authenticated",
           frame_origin="archived_decision_issue")
    c.execute("INSERT OR IGNORE INTO screening_audit(id,created,payload) VALUES(?,?,?)",(aid,a["created"],dump(a)))
    return _status(c,_read(c,aid))


def worklist(c, p):
    fields(p,("id","assignee"))
    a=_read(c,p["id"])
    actor=p["assignee"]
    role="screen" if actor==a["screen_assignee"] else "adjudication" if actor==a["adjudicator"] else None
    if not role:
        raise ValueError("Исполнитель не назначен")
    judgments=_judgments(c,a["id"])
    sampled={r["record_id"] for r in a["sample"]}
    items=[]
    for r in a["frame"]:
        rid=r["record_id"]
        if rid not in sampled or (role=="adjudication" and (rid,"screen") not in judgments):
            continue
        items.append(dict(record_id=rid,name=r["name"],url=r["url"],source_ref=r["source_ref"],
                          submitted=(rid,role) in judgments))
    return dict(id=a["id"],role=role,frame_sha256=a["frame_sha256"],rubric=a["rubric"],items=items)


def label(c, p):
    required=("id","record_id","role","assignee","decision","rationale","evidence_ref","evidence_sha256","frame_sha256")
    fields(p,required,("stratum","probability_fraction","weight"))
    a=_read(c,p["id"])
    if p["frame_sha256"]!=a["frame_sha256"]:
        raise ValueError("Метка относится к иной версии основы")
    role=p["role"]
    if role not in ROLES or p["assignee"]!=a["screen_assignee" if role=="screen" else "adjudicator"]:
        raise ValueError("Исполнитель не соответствует назначенной роли")
    draw=next((r for r in a["sample"] if r["record_id"]==p["record_id"]),None)
    if not draw or any(k in p and p[k]!=draw[k] for k in ("stratum","probability_fraction","weight")):
        raise ValueError("Запись не в закреплённой выборке либо указана не её страта/вероятность/вес")
    if p["decision"] not in DECISIONS or not isinstance(p["evidence_sha256"],str) or not SHA.fullmatch(p["evidence_sha256"]):
        raise ValueError("Для метки нужно решение и SHA-256 исходного обоснования")
    data={k:p[k] for k in required}
    data.update(rationale=text(p["rationale"]),evidence_ref=text(p["evidence_ref"],500))
    judgments=_judgments(c,a["id"])
    if role=="adjudication" and (p["record_id"],"screen") not in judgments:
        raise ValueError("Сначала требуется отдельная первичная разметка")
    if role=="adjudication" and judgments[p["record_id"],"screen"]["evidence_sha256"]==p["evidence_sha256"]:
        raise ValueError("Нужен отдельный исходный артефакт независимой разметки")
    old=judgments.get((p["record_id"],role))
    if old and {k:old[k] for k in required}!=data:
        raise ValueError("Ранее принятое решение зафиксировано")
    if not old:
        c.execute("INSERT INTO screening_judgment VALUES(?,?,?,?,?)",(a["id"],p["record_id"],role,now(),dump(data)))
    return dict(id=a["id"],record_id=p["record_id"],role=role,state="recorded",replayed=bool(old))


def dispatch(op,p):
    with db(op in ("create","label")) as c:
        init(c)
        if op=="create": return create(c,p)
        if op=="label": return label(c,p)
        if op=="worklist": return worklist(c,p)
        if op=="status":
            fields(p,("id",))
            return _status(c,_read(c,p["id"]))
        if op=="list":
            fields(p,())
            rows=[]
            for row in c.execute("SELECT payload FROM screening_audit ORDER BY created DESC,id"):
                a=json.loads(row[0])
                rows.append(dict(id=a["id"],created=a["created"],before=a["context"]["before"],after=a["context"]["after"],
                                 frame_size=len(a["frame"]),sample_size=len(a["sample"])))
            return dict(audits=rows)
        raise ValueError("Неизвестная операция аудита")
