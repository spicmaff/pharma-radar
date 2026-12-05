"""Public numerical trial results from three version-pinned NCBI EFetch abstracts.

The raw abstract is neither stored nor redistributed. Paragraph hashes identify the
exact abstract version. Structured numbers have a source population, comparator,
time, unit, analysis role, and statistic. No row implies a cross-trial comparison.
"""
from __future__ import annotations

import datetime as dt
import hashlib
import json
import re
from copy import deepcopy
from decimal import Decimal
from functools import lru_cache

from run_evidence import stamp

VERSION="pubmed.clinical_projection/1"
BIBLIO="pubmed.bibliography.v1"
NOTICES={"RetractionIn","RetractionOf","ErratumIn","ErratumFor","ExpressionOfConcernIn","ExpressionOfConcernFor",
         "UpdateIn","CorrectedandRepublishedIn","CorrectedandRepublishedFrom","RetractedandRepublishedIn",
         "RetractedandRepublishedFrom"}
PAPERS={
    "nct05051579":dict(pmid="37351564",doi="10.1056/NEJMoa2302392",name="Orforglipron",
        population="Взрослые без диабета, с ожирением либо избыточной массой тела и связанным заболеванием.",
        endpoint="Изменение массы тела относительно исходного значения",primary_weeks=[26],
        methods="46fe5e04c693f7f0f3545635be136a67dd8a4e0484e6e8cb28beffb3755ff83e",
        results="795edc07a0f283bcf953ceac93bf58e8a4fb470828761a3ef184378cd3047ada",
        tokens="272 108.7 37.9 26 -8.6 -12.6 -2.0 36 -9.4 -14.7 -2.3 10 36 46 75 9 10 17 1"),
    "nct04881760":dict(pmid="37366315",doi="10.1056/NEJMoa2301972",name="Retatrutide",
        population="Взрослые с ИМТ ≥30 кг/м² либо 27–<30 кг/м² и связанным заболеванием.",
        endpoint="Изменение массы тела относительно исходного значения",primary_weeks=[24],
        methods="6245249d06932aa5e0dc2006711cdefebcf7affa0715d7e11f4e471cbfc4e8f2",
        results="0e2e1bca6226f95f51e8a9a7231e960c973d1fa3c8dd1b7c7a0833bcc6492ef0",
        tokens="338 51.8 24 -7.2 1 -12.9 4 -17.3 8 -17.5 12 -1.6 48 -8.7 1 -17.1 4 -22.8 8 -24.2 12 -2.1 48 5 10 15 92 75 60 4 100 91 75 8 100 93 83 12 27 9 2 2 4 24"),
    "nct03318523":dict(pmid="35921450",doi="10.1056/NEJMoa2203395",name="Cinpanemab",
        population="Участники исследования SPARK с ранней болезнью Паркинсона.",
        endpoint="Изменение суммарного балла MDS-UPDRS относительно исходного",primary_weeks=[52,72],
        methods="1ef93e336a29aa656e048b941eed036d930493a49a054bdf566941fb8b782219",
        results="9000ca792c88bf481b63fd487b3904fea989c5358004451a84e212f93cdd0fd9",
        tokens="357 100 55 250 102 1250 100 3500 72 52 10.8 10.5 250 11.3 1250 10.9 3500 -0.3 95 -4.9 4.3 0.90 0.5 95 -3.3 4.3 0.80 0.1 95 -3.8 4.0 0.97 72 72 52 -0.9 95 -5.6 3.8 250 0.6 95 -3.3 4.4 1250 -0.8 95 -4.6 3.0 3500 52"),
}


def _hash(value):
    return hashlib.sha256(value).hexdigest()


def _dump(o):
    return json.dumps(o,ensure_ascii=False,sort_keys=True,separators=(",",":"),allow_nan=False).encode()


def _locator(spec):
    return "PMID "+spec["pmid"]+" · Abstract/RESULTS"


def _rows(aid,tokens):
    spec=PAPERS[aid]
    number=[int(t) if "." not in t else float(Decimal(t)) for t in tokens]
    rows=[]
    def add(key,label,value,unit,statistic,role,arm=None,comparator=None,week=None,**extra):
        rows.append(dict(id=key,label=label,value=value,unit=unit,kind="reported",statistic=statistic,role=role,
                         arm=arm,comparator=comparator,week=week,population=spec["population"],denominator=None,
                         source={"url":"https://pubmed.ncbi.nlm.nih.gov/"+spec["pmid"]+"/","locator":_locator(spec),
                                 "results_sha256":spec["results"]},**extra))
    add("trial-n","Число рандомизированных" if aid=="nct05051579" else "Число включённых",
        number[0],"patients","count","trial_population","all")
    if aid=="nct05051579":
        for week,label,i,j,k in ((26,"primary",4,5,6),(36,"secondary",8,9,10)):
            add(f"weight-active-{week}",f"Изменение массы по дозовым группам, неделя {week}",sorted([number[i],number[j]]),
                "percent_baseline_weight","range_of_arm_means",label,"orforglipron_dose_cohorts",week=week,
                range_type="across_doses",interval_type=None)
            add(f"weight-placebo-{week}",f"Изменение массы в группе плацебо, неделя {week}",number[k],
                "percent_baseline_weight","arm_mean",label,"placebo",week=week)
        add("responders-active-36","Снижение массы ≥10% к 36-й неделе",number[13:15],"percent_participants",
            "range_of_arm_proportions","secondary","orforglipron_dose_cohorts",week=36,range_type="across_doses")
        add("responders-placebo-36","Снижение массы ≥10% в группе плацебо",number[15],"percent_participants",
            "arm_proportion","secondary","placebo",week=36)
        add("gi-discontinuation","Прекращение приёма из-за желудочно-кишечных явлений",number[16:18],
            "percent_participants","range_of_arm_proportions","safety","orforglipron_dose_cohorts",
            range_type="across_doses",event_window="during_treatment")
    elif aid=="nct04881760":
        arms=["1mg","4mg_combined","8mg_combined","12mg","placebo"]
        for week,role,indices in ((24,"primary",[3,5,7,9,11]),(48,"secondary",[13,15,17,19,21])):
            for arm,idx in zip(arms,indices):
                add(f"weight-{arm}-{week}",f"Изменение массы, {arm}, неделя {week}",number[idx],"percent_baseline_weight",
                    "least_squares_arm_mean",role,arm,week=week)
        for arm,index in (("4mg_combined",26),("8mg_combined",30),("12mg",34),("placebo",38)):
            for offset,level in enumerate((5,10,15)):
                add(f"responders-{arm}-{level}",f"Снижение массы ≥{level}% к 48-й неделе, {arm}",number[index+offset],
                    "percent_participants","arm_proportion","secondary",arm,week=48)
        add("ae-gi","Наиболее частая группа нежелательных явлений","gastrointestinal","category",
            "reported_event_category","safety","retatrutide")
        add("heart-rate-peak","Пик увеличения частоты пульса",number[43],"weeks_since_baseline",
            "reported_peak_time","safety","retatrutide")
    else:
        arms=("placebo","250mg","1250mg","3500mg")
        for arm,idx in zip(arms,(1,2,4,6)):
            add("randomized-"+arm,"Рандомизированы, "+arm,number[idx],"patients","count","trial_population",arm)
        for arm,idx in zip(arms,(10,11,13,15)):
            add("score-"+arm+"-52","Изменение MDS-UPDRS, "+arm,number[idx],"MDS_UPDRS_points",
                "arm_change","primary",arm,week=52)
        for arm,idx in zip(arms[1:],(17,22,27)):
            add("contrast-"+arm+"-52","Скорректированная разность с плацебо, "+arm,number[idx],"MDS_UPDRS_points",
                "adjusted_mean_difference","primary",arm,"placebo",52,ci95=number[idx+2:idx+4],p_value=number[idx+4])
        for arm,idx in zip(arms[1:],(35,40,45)):
            add("contrast-"+arm+"-72","Раннее и отсроченное начало, "+arm,number[idx],"MDS_UPDRS_points",
                "adjusted_mean_difference","primary",arm,"pooled_delayed_start_cinpanemab_at_week_52",
                72,ci95=number[idx+2:idx+4])
        add("study-stop","Остановка после промежуточного анализа","stopped_for_lack_of_efficacy","category",
            "trial_conduct","study_stop","all",week=72)
        add("reported-ae","Часто отмеченные нежелательные явления",["headache","nasopharyngitis","falls"],
            "event_categories","reported_event_categories","safety","cinpanemab")
    return rows


def _abstain(reason):
    return dict(schema=VERSION,status="abstained",reason=reason,observations=[])


def extract_projection(aid,article):
    """Match both source paragraphs + identifiers before decoding validated numeric slots."""
    spec=PAPERS.get(aid)
    if not spec or article is None or article.tag!="PubmedArticle":
        return _abstain("unsupported_article")
    base="./MedlineCitation/Article/"
    ids=article.findall("./MedlineCitation/PMID")
    dois=article.findall("./PubmedData/ArticleIdList/ArticleId[@IdType='doi']")
    accessions=[s.text for bank in article.findall(base+"DataBankList/DataBank")
                if (bank.findtext("DataBankName") or "").casefold()=="clinicaltrials.gov"
                for s in bank.findall("AccessionNumberList/AccessionNumber")]
    if len(ids)!=1 or ids[0].text!=spec["pmid"] or len(dois)!=1 or (dois[0].text or "").casefold()!=spec["doi"].casefold() or set(accessions)!={aid.upper()}:
        return _abstain("identifier_mismatch")
    flags={n.get("RefType") for n in article.findall("./MedlineCitation/CommentsCorrectionsList/CommentsCorrections")}
    types={(n.text or "").casefold() for n in article.findall(base+"PublicationTypeList/PublicationType")}
    if flags & NOTICES or types & {"retracted publication","retraction of publication","published erratum","expression of concern"}:
        return _abstain("publication_notice_requires_review")
    texts={}
    for section in article.findall(base+"Abstract/AbstractText"):
        label=(section.get("Label") or section.get("NlmCategory") or "").lower()
        if label in ("methods","results"):
            if label in texts:
                return _abstain("ambiguous_abstract_section")
            texts[label]=" ".join("".join(section.itertext()).split())
    if any(_hash(texts.get(key,"").encode())!=spec[key] for key in ("methods","results")):
        return _abstain("section_version_mismatch")
    tokens=re.findall(r"(?<![A-Za-z])[-+]?[0-9]+(?:\.[0-9]+)?",texts["results"])
    if tokens!=spec["tokens"].split():
        return _abstain("numeric_version_mismatch")
    return _projection(aid,tokens)


def _projection(aid,tokens):
    spec=PAPERS[aid]
    return dict(schema=VERSION,status="verified",pmid=spec["pmid"],doi=spec["doi"],trial=aid.upper(),
                methods_sha256=spec["methods"],results_sha256=spec["results"],retains_abstract=False,
                observations=_rows(aid,tokens))


@lru_cache(maxsize=3)
def _expected_digest(aid):
    return _hash(_dump(_projection(aid,PAPERS[aid]["tokens"].split())))


def _check_row(aid,row,cutoff=None):
    spec=PAPERS.get(aid)
    if not spec or row is None:
        return "source_unavailable",None
    row=dict(row)
    if row.get("asset")!=aid or row.get("source")!="PubMed" or row.get("url")!="https://pubmed.ncbi.nlm.nih.gov/"+spec["pmid"]+"/":
        return "source_identity_mismatch",None
    try:
        available=stamp(cutoff,day_end=True) if cutoff else dt.datetime.now(dt.timezone.utc)
        if max(stamp(row.get("captured")),stamp(row.get("version_observed_at") or row["captured"]))>available:
            return "unavailable_as_of",None
    except (ValueError,TypeError):
        return "unavailable_as_of",None
    if row.get("source_state","archived")!="archived":
        return "source_inactive_at_cutoff",None
    body=row.get("body")
    if not isinstance(body,bytes) or _hash(body)!=row.get("hash"):
        return "source_integrity_failed",None
    try:
        archived=json.loads(body)
        from discovery_ext import _upper_date
        indexed=_upper_date(archived.get("indexed_date"))
        if indexed is not None and indexed>stamp(row["captured"]).date():
            return "source_index_chronology_unverified",None
        proj=archived.get("clinical_projection") or {}
        if (archived.get("schema")!=BIBLIO or archived.get("asset")!=aid or archived.get("pmid")!=spec["pmid"]
            or (archived.get("doi") or "").casefold()!=spec["doi"].casefold() or archived.get("nct")!=aid.upper()
            or set(archived.get("trial_accessions") or [])!={aid.upper()}):
            return "source_identity_mismatch",None
        types={t.casefold() for t in archived.get("publication_types",[])}
        if (any(n.get("type") in NOTICES for n in archived.get("notices",[]))
                or types & {"retracted publication","retraction of publication","published erratum","expression of concern"}):
            return "publication_notice_requires_review",None
        if proj.get("status")=="abstained":
            return "projection_abstained",None
        if _hash(_dump(proj))!=_expected_digest(aid):
            return "unverified_clinical_projection",None
    except (ValueError,TypeError,AttributeError):
        return "malformed_projection",None
    return "documented",proj


def latest_observation(conn,aid,as_of=None):
    """Read the exact dated PMID observation, including hash reappearances, in caller's transaction."""
    spec=PAPERS.get(aid)
    if not spec:
        return None
    cutoff=stamp(as_of,day_end=True) if as_of else dt.datetime.now(dt.timezone.utc)
    url="https://pubmed.ncbi.nlm.nih.gov/"+spec["pmid"]+"/"
    query="""SELECT o.*,s.body,s.mime FROM observation o LEFT JOIN snapshot s ON o.hash=s.hash
             WHERE o.asset=? AND o.source='PubMed' AND o.url=?"""
    rows={}
    for r in conn.execute(query,(aid,url)):
        seen=stamp(r["captured"])
        if seen<=cutoff:
            rows[r["id"]]=(seen,dict(r))
    if rows and conn.execute("SELECT 1 FROM sqlite_master WHERE name='discovery_visit'").fetchone():
        for oid,at in conn.execute("""SELECT v.observation_id,v.at FROM discovery_visit v JOIN observation o ON o.id=v.observation_id
                                       WHERE o.asset=? AND o.source='PubMed' AND o.url=?""",(aid,url)):
            time=stamp(at)
            if oid in rows and rows[oid][0]<time<=cutoff:
                rows[oid]=(time,rows[oid][1])
    if not rows:
        return None
    seen,row=max(rows.values(),key=lambda x:(x[0],x[1]["id"]))
    source_state="archived"
    if conn.execute("SELECT 1 FROM sqlite_master WHERE name='knowledge_source_state'").fetchone():
        state=conn.execute("""SELECT status FROM knowledge_source_state WHERE observation=? AND at<=?
                              ORDER BY at DESC LIMIT 1""",(row["id"],cutoff.isoformat(timespec="microseconds"))).fetchone()
        if state:source_state=state[0]
    return dict(row,version_observed_at=seen.isoformat(),source_state=source_state)


def profile(aid,opts,latest_pubmed_row):
    opts=opts or {}
    cutoff=opts.get("as_of")
    spec=PAPERS.get(aid,{})
    status,p=_check_row(aid,latest_pubmed_row,cutoff)
    out=dict(schema=VERSION,asset_id=aid,name=spec.get("name",aid),study_id=aid.upper(),as_of=cutoff,
             kind="verified_primary_publication" if p else "primary_publication_review",status=status,
             scope={},observations=[],graph={"nodes":[],"edges":[]},bindings=[],unknowns=[],provenance=[],
             approval_status="unknown_from_this_publication",regulatory_action_date=None,replay_eligible=False)
    if not p:
        out["unknowns"]=["На указанную дату отсутствует допустимая проверенная версия публикации: "+status]
        return out
    row=dict(latest_pubmed_row)
    src=dict(url=row["url"],locator=_locator(spec),hash=row["hash"],captured=row["captured"],id=row["id"],
             methods_sha256=spec["methods"],results_sha256=spec["results"],pmid=spec["pmid"],doi=spec["doi"],trial=aid.upper())
    out["observations"]=deepcopy(p["observations"])
    out.update(scope=dict(population=spec["population"],intervention=spec["name"],endpoint=spec["endpoint"],
                          primary_weeks=spec["primary_weeks"],time_zero="исходное измерение",
                          comparator="См. компаратор конкретной оценки",study_family=aid.upper(),phase="II"),
               provenance=[src],archived_sources=[src],evidence_clock="local_capture_of_hash_pinned_projection",
               unknowns=["Эта публикация не идентифицирует сравнительный эффект между разными исследованиями.",
                         "Не определены средняя фактическая длительность лечения, переносимость эффекта и экономика в РФ.",
                         "ДИ и знаменатели по группам приведены только там, где они указаны в проверенном резюме."])
    nodes=[dict(id="paper",label="PMID "+spec["pmid"],kind="source"),dict(id="trial",label=aid.upper(),kind="trial")]
    edges=[dict(source="paper",target="trial",relation="первичная публикация")]
    for item in out["observations"]:
        nodes.append(dict(id=item["id"],label=item["label"],kind="observation"))
        edges.append(dict(source="paper",target=item["id"],relation="версия RESULTS"))
    out["graph"]=dict(nodes=nodes,edges=edges)
    if "cohort" in opts or "comparison" in opts:
        from clinical_space import cohort_analysis,method_gate
        if "cohort" in opts:out["user_cohort"]=cohort_analysis(opts["cohort"])
        if "comparison" in opts:out["comparison"]=method_gate(opts["comparison"])
    return out


def trusted_facts(o):
    """Return evidence_chain atoms from verified projection bytes; never admit a changed value by URL."""
    row=dict(o)
    aid=row.get("asset")
    _,p=_check_row(aid,row)
    if not p:
        return []
    atoms=[]
    for item in p["observations"]:
        # Keep uncertainty, role and statistic in the semantic scope; a dose range
        # and a confidence interval may have the same endpoints but different uses.
        scope=dict(study=aid.upper(),population=item["population"],intervention=item.get("arm"),comparator=item.get("comparator"),
                   outcome=item["id"],horizon_weeks=item["week"],statistic=item["statistic"],role=item["role"],
                   pmid=p["pmid"],doi=p["doi"],ci95=item.get("ci95"),p_value=item.get("p_value"),range_type=item.get("range_type"))
        value=item["value"]
        locator="clinical_projection/observations[id="+item["id"]+"]; "+_locator(PAPERS[aid])
        quote=_dump(value).decode()  # exact serialized value in the stored projection, not a quotation from the article
        atoms.append(dict(fact=dict(metric=item["id"],value=value,unit=item["unit"],scope=scope),
                          text=item["label"]+" · "+quote+" "+item["unit"],quote=quote,locator=locator))
    return atoms
