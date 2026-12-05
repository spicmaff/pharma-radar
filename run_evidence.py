"""Frozen local evidence and deterministic, route-scoped obligation readers.

Only the controller constructs a packet. Packets never request an external service.
The trial pointer reader verifies the value against the archived bytes; a PDF URL,
generic analyst note, catalogue claim or registry site is not a clinical or legal ruling.
"""
from __future__ import annotations

import datetime as dt
from contextlib import nullcontext
import hashlib
import json
import math
import re
from decimal import Decimal
from urllib.parse import urlsplit

from store import db, dump, sha

VERSION = "local-obligations/1.1"
DOMAINS = ("identity", "clinical", "regulatory", "rights", "cmc", "market", "competition", "economics")
ROUTES = ("license_import", "license_local_manufacture", "contract_manufacture", "own_development")
QUESTIONS = {
    "identity": "Какая архивная запись идентифицирует исследуемый объект?",
    "clinical": "Подтверждена ли клиническая применимость для заданной популяции?",
    "regulatory": "Проверен ли регуляторный путь для показания и территории?",
    "rights": "Доступны ли необходимые права для этого маршрута на территории и горизонте?",
    "cmc": "Подтверждены ли площадка, мощности и пригодность технологического процесса?",
    "market": "Подтверждены ли доступ, популяция и условия рынка для этого сценария?",
    "competition": "Сопоставимы ли конкурентные альтернативы по популяции и горизонту?",
    "economics": "При каких допущениях маршрут проходит экономический порог?",
    "audit": "Сохранены ли источники, условия применимости и открытые обязательства?",
}
GATES = ("clinical", "regulatory", "rights", "cmc", "market", "competition")
PUBLIC_HOSTS = {
    "PubMed":{"pubmed.ncbi.nlm.nih.gov"},
    "ClinicalTrials.gov":{"clinicaltrials.gov"}, "FDA":{"accessdata.fda.gov","www.accessdata.fda.gov","www.fda.gov"},
    "EMA":{"ema.europa.eu","www.ema.europa.eu"},"PMDA":{"pmda.go.jp","www.pmda.go.jp"},
    "NMPA":{"english.nmpa.gov.cn","www.nmpa.gov.cn"},"Росздравнадзор":{"roszdravnadzor.gov.ru","www.roszdravnadzor.gov.ru"},
}
QUALIFIED_REVIEW = {
    "clinical": "clinical_reviewer", "regulatory": "regulatory_reviewer",
    "rights": "legal_reviewer", "cmc": "cmc_reviewer",
    "market": "market_reviewer", "competition": "clinical_reviewer",
}


def stamp(value, *, day_end=False):
    if not isinstance(value, str) or not value:
        raise ValueError("Требуется дата ISO или дата/время с часовым поясом")
    if len(value) == 10:
        date = dt.date.fromisoformat(value)
        time = dt.time.max if day_end else dt.time.min
        return dt.datetime.combine(date, time, dt.timezone.utc)
    instant = dt.datetime.fromisoformat(value.replace("Z", "+00:00"))
    if instant.tzinfo is None:
        raise ValueError("Для времени требуется часовой пояс")
    return instant.astimezone(dt.timezone.utc)


def fingerprint(value):
    return sha(dump(value).encode())


def relevant_domains(route, deep):
    domains = list(DOMAINS)
    # Outsourcing or manufacturing is route-specific. Supply/CMC remains an open
    # feasibility question even for import; the underlying evidence differs.
    if not deep:
        domains.remove("competition")
    return domains


def parse_registry(row, body, src):
    if row["source"] != "ClinicalTrials.gov" or not row["url"].startswith("https://clinicaltrials.gov/study/"):
        return []
    try:
        p = json.loads(body)["protocolSection"]
        i = p["identificationModule"]
        nct = i["nctId"]
        if not re.fullmatch(r"NCT\d{8}", nct) or row["url"].rstrip("/").split("/")[-1] != nct:
            return []
    except (ValueError, KeyError, TypeError):
        return []
    findings = []
    fields = [("identity", "trial_id", "identificationModule", "nctId"),
              ("clinical", "study_status", "statusModule", "overallStatus"),
              ("clinical", "phase", "designModule", "phases"),
              ("clinical", "condition", "conditionsModule", "conditions")]
    for domain, predicate, block, key in fields:
        value = p.get(block, {}).get(key)
        if isinstance(value, (str, list)) and value:
            pointer = "/protocolSection/" + block + "/" + key
            findings.append(dict(id=fingerprint([src["hash"], pointer]), domain=domain, predicate=predicate,
                                 source_id=src["id"], locator=pointer, lineage=nct, value=value,
                                 status="source_verified", polarity="supports", scope={"trial": nct},
                                 verifier="ctgov.json-pointer/1", kind="observation"))
    return findings


def lineage_key(scope, source):
    """Collapse mirrors/regions to a trial family; publication IDs are weaker fallback keys."""
    explicit = " ".join(str(scope.get(k) or "") for k in ("study","study_id","trial","nct_id","nct","study_family"))
    nct = re.search(r"\bNCT[ -]?(\d{8})\b",explicit,re.IGNORECASE)
    if nct:
        return "NCT"+nct.group(1)
    family = (scope.get("trial_family_id") or scope.get("study_family") or "").strip().casefold()
    if family:
        return "family:"+family
    values = (scope.get("doi") or "",scope.get("pmid") or "",source.get("url") or "")
    doi = re.search(r"(10\.\d{4,9}/[^\s?#]+)"," ".join(map(str,values)),re.IGNORECASE)
    if doi:
        return "doi:"+doi.group(1).lower().rstrip(".,)")
    pmid = re.search(r"(?:pubmed\.ncbi\.nlm\.nih\.gov/|pmid:?\s*)(\d{1,10})", " ".join(map(str,values)),re.IGNORECASE)
    if pmid or str(scope.get("pmid","")).isdigit():
        return "pmid:"+ (pmid.group(1) if pmid else str(scope["pmid"]))
    return "unresolved_family"


def _knowledge_projection(c, asset_id, at, private, sources):
    """Project the authoritative admission state as recorded at a single instant."""
    if not c.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='knowledge_node'").fetchone():
        return [], []
    at_text = at.isoformat(timespec="microseconds")
    current_sources = {s["id"]:s for s in sources if current_source(s)}
    edges = {}
    for parent,child,relation in c.execute("""SELECT e.parent,e.child,e.relation FROM knowledge_edge e
            JOIN knowledge_node n ON n.id=e.child WHERE n.asset=? AND e.created<=? ORDER BY e.child,e.parent,e.relation""",(asset_id,at_text)):
        edges.setdefault(child,[]).append(dict(parent=parent,relation=relation))
    rows = c.execute("""SELECT n.*, (SELECT ks.status FROM knowledge_state ks WHERE ks.node=n.id AND ks.at<=?
                         ORDER BY ks.at DESC LIMIT 1) admission FROM knowledge_node n
                         WHERE n.asset=? AND n.recorded<=? ORDER BY n.recorded,n.id""",(at_text,asset_id,at_text))
    metadata, facts = [], []
    for row in rows:
        kind = row["kind"]
        body = json.loads(row["body"])
        parents = edges.get(row["id"],[])
        if not private and (kind != "ClaimVersion" or body.get("origin") not in ("registry_projection","curated_benchmark","primary_paper_verified_projection")):
            continue
        admission = row["admission"] or "unknown"
        summary = dict(id=row["id"],kind=kind,version=row["version"],recorded_at=row["recorded"],
                       status=admission if private or admission in ("accepted","conditional") else "withheld",
                       dependencies=parents,access="private" if private else "public")
        if kind == "ClaimVersion":
            fact = body.get("fact") or {}
            metric = fact.get("metric")
            sources_for_claim = [p["parent"][2:] for p in parents if p["parent"].startswith("s:") and p["relation"]=="support"]
            if body.get("source_id") and body["source_id"] not in sources_for_claim:
                sources_for_claim.append(body["source_id"])
            eligible = sorted(oid for oid in sources_for_claim if oid in current_sources)
            if body.get("source_hash"):
                eligible = [oid for oid in eligible if current_sources[oid]["hash"] == body["source_hash"]]
            valid = ((not body.get("valid_from") or stamp(body["valid_from"]) <= at) and
                     (not body.get("valid_to") or at < stamp(body["valid_to"])))
            if not private and not eligible:
                continue
            summary.update(metric=metric,scope=fact.get("scope"),valid_at_cutoff=valid,current_support=eligible)
            if eligible and metric and fact.get("scope") and valid:
                source_id=eligible[0]
                link = next((l for l in body.get("links",[]) if l.get("observation_id")==source_id and l.get("relation")=="support"),{})
                locator = body.get("locator") or link.get("locator")
                family = lineage_key(fact["scope"],current_sources[source_id])
                facts.append(dict(id=row["id"],source_id=source_id,domain="clinical",predicate=metric,
                                  value=fact.get("value"),unit=fact.get("unit"),scope=fact["scope"],
                                  status=summary["status"],locator=locator,lineage=family,kind="admitted_claim_version",
                                  polarity="supports",recorded_at=row["recorded"],version=row["version"],
                                  verifier="versioned_local_admission/1"))
        elif kind == "ParameterBinding":
            summary.update({key:body.get(key) for key in ("target","value","unit","kind","period","scope","assessment_scope") if key!="kind"})
            summary["binding_kind"] = body.get("kind")
        elif kind == "ClinicalCohort":
            summary.update(assessment_scope=body.get("scope"))
        elif kind == "Calculation":
            summary.update(assessment_scope=body.get("assessment_scope"),summary=body.get("summary"),
                           method_version=body.get("method_version"),input_hash=body.get("input_hash"),
                           result_hash=body.get("result_hash"),case_id=(body.get("inputs") or {}).get("case_id"),
                           interpretation=body.get("interpretation"))
        elif kind == "Decision":
            summary.update(route=body.get("route"),territory=body.get("territory"),
                           assessment_scope=body.get("assessment_scope"),expert_status=body.get("expert_status"))
        else:
            continue
        metadata.append(summary)
    return metadata, facts


def local_context(asset_id, *, cutoff=None, private=False, route="license_import", territory="RU",
                  company=None, company_version=None, indication=None, population=None, horizon=None, site=None, _connection=None):
    """Read immutable snapshots under a consistent SQLite read transaction.

    A historical packet uses conservative knowledge-time semantics: known locally by
    the cutoff. The captured hash establishes availability by capture. Later captures
    are never reconstructed from a publication date or current mutable tables.
    """
    as_of = stamp(cutoff, day_end=True) if cutoff else None
    with (nullcontext(_connection) if _connection is not None else db()) as c:
        if _connection is None:
            c.execute("BEGIN")
        asset = c.execute("SELECT id,name,payload FROM asset WHERE id=?", (asset_id,)).fetchone()
        if not asset:
            raise KeyError("Досье не найдено")
        query = """SELECT o.id,o.source,o.url,o.hash,o.captured,o.summary,s.body,s.mime
                   FROM observation o LEFT JOIN snapshot s ON s.hash=o.hash WHERE o.asset=?
                   ORDER BY o.captured DESC,o.id DESC"""
        visits = {}
        if c.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='discovery_visit'").fetchone():
            for oid,visit in c.execute("""SELECT v.observation_id,v.at FROM discovery_visit v JOIN observation o
                                          ON o.id=v.observation_id WHERE o.asset=? ORDER BY v.at""",(asset_id,)):
                if not as_of or stamp(visit) <= as_of:
                    visits[oid] = visit
        chosen, ages = {}, {}
        for row in c.execute(query, (asset_id,)):
            if as_of and stamp(row["captured"]) > as_of:
                continue
            seen = max(stamp(row["captured"]),stamp(visits.get(row["id"],row["captured"])))
            rank = (seen,row["id"])
            if row["url"] not in ages or rank > ages[row["url"]]:
                chosen[row["url"]] = row
                ages[row["url"]] = rank
        sources, records = [], []
        source_states = {}
        if c.execute("SELECT 1 FROM sqlite_master WHERE name='knowledge_source_state'").fetchone():
            until = (as_of or dt.datetime.now(dt.timezone.utc)).isoformat(timespec="microseconds")
            source_states = dict(c.execute("""SELECT st.observation, st.status FROM knowledge_source_state st
                                      JOIN observation o ON o.id=st.observation
                                      WHERE o.asset=? AND st.at<=? ORDER BY st.at""", (asset_id, until)))
        for url, row in sorted(chosen.items()):
            body = row["body"]
            verified = body is not None and hashlib.sha256(body).hexdigest() == row["hash"]
            summary = json.loads(row["summary"])
            parsed = urlsplit(url)
            public_origin = parsed.scheme == "https" and parsed.hostname in PUBLIC_HOSTS.get(row["source"],set())
            access = "public" if public_origin and summary.get("access","public") == "public" else "private"
            if not private and access == "private":
                continue
            src = dict(id=row["id"], hash=row["hash"], url=url, provider=row["source"],
                       captured_at=row["captured"], available_at=row["captured"], availability_basis="locally_captured",
                       version_observed_at=ages[url][0].isoformat(),
                       publication_time=summary.get("source_date"), event_time=None,
                       access=access, integrity="verified" if verified else "unavailable",
                       status=source_states.get(row["id"], "archived"), locator=summary.get("locator"), mime=row["mime"])
            sources.append(src)
            if verified and row["mime"] == "application/json":
                records += parse_registry(row, body, src)
        if as_of and not any(s["integrity"] == "verified" for s in sources):
            raise ValueError("Нет проверенного архивного снимка, захваченного к указанной дате")
        assumptions = None
        reviews, route_reviews = [], []
        if private:
            for r in c.execute("SELECT * FROM revision WHERE asset=? ORDER BY number DESC", (asset_id,)):
                if as_of and stamp(r["at"]) > as_of:
                    continue
                payload = json.loads(r["payload"])
                if r["kind"] == "scenario" and assumptions is None:
                    # This legacy model projects 12-month economics. Its number is
                    # conditional on the editable model, never a cleared deal gate.
                    summary = {k: payload[k] for k in ("starts", "packs", "sales", "carry", "pv") if k in payload}
                    assumptions = dict(kind="saved_projection", revision_id=r["id"], version=r["number"],
                                       captured_at=r["at"], inputs=payload.get("inputs", {}), summary=summary,
                                       currency="RUB", period="12 months", access="private")
                elif r["kind"] == "route_evidence":
                    route_reviews.append(dict(id=r["id"],at=r["at"],kind=r["kind"],data=payload))
                elif r["kind"] in ("review", "decision"):
                    reviews.append(dict(id=r["id"], kind=r["kind"], at=r["at"], version=r["number"],
                                        choice=payload.get("choice"), admission="context_only"))
        payload = json.loads(asset["payload"])
        chosen_indication = indication or (None if as_of else payload.get("indication"))
        if route_reviews and company and chosen_indication:
            from discovery_ext import product_routes
            archive_sources = [dict(s,captured=s["captured_at"]) for s in sources if current_source(s)]
            asset_view = dict(id=asset_id,indication=chosen_indication,sources=archive_sources,history=route_reviews)
            params = dict(company=company,territory=territory,indication=chosen_indication)
            if cutoff:
                params["as_of"] = stamp(cutoff,day_end=True).isoformat()
            if site:
                params["site"] = site
            assessment = product_routes(asset_view,params)
            aliases = {"license_import":"license","license_local_manufacture":"transfer",
                       "own_development":"own","contract_manufacture":"partner"}
            groups = {"rights":"rights","fto":"rights","regulatory":"regulatory","access":"market","license_terms":"rights"}
            for product in assessment["routes"]:
                if product["id"] != aliases.get(route):
                    continue
                for requirement in product["requirements"]:
                    for item in requirement["evidence"]:
                        if not item.get("source_id"):
                            # An external identifier + digest alone does not establish access to bytes.
                            continue
                        scope = dict(asset_id=asset_id,territory=territory,route=route,company=company,
                                     indication=chosen_indication,site=site or "unspecified",company_version=company_version or "unspecified",
                                     horizon=str(horizon or "unspecified"), population=population or "unspecified")
                        records.append(dict(id=item["revision_id"],source_id=item["source_id"],kind="attestation",
                                            domain=groups.get(requirement["id"],"cmc"),predicate="operator_route_review",
                                            value=item["assessment"],requirement=requirement["id"],status="attributed",
                                            scope=scope,locator=item["locator"],lineage=item["source_hash"],reviewer=item["expert"],
                                            reviewed_at=item["recorded_at"],valid_from=item["effective_from"],valid_to=item["expires"],
                                            gate_state=requirement["state"]))
        if private and not as_of:
            from evidence_bridge import project
            records.extend(project(c, sources, dict(asset_id=asset_id,route=route,territory=territory,company=company,company_version=company_version,site=site,horizon=str(horizon or ''),population=population,indication=chosen_indication)))
        knowledge, claim_facts = _knowledge_projection(c,asset_id,as_of or dt.datetime.now(dt.timezone.utc),private,sources)
        # When a registry atom has its own admission stream, expose its source value
        # through that stream. A raw JSON pointer cannot undo a challenge.
        controlled = {x["source_id"] for x in claim_facts if x["predicate"] == "recruitment_status"}
        records = [r for r in records if r["predicate"] != "study_status" or r["source_id"] not in controlled]
        records.extend(claim_facts)
        # Today's free-text profile is not a historical input. The public dataset
        # can associate an archived source with an existing asset id, nothing more.
        return dict(asset_id=asset_id, title=asset_id if as_of else asset["name"],
                    indication=chosen_indication,
                    access="private" if private else "public", source_mode="stored_dossier",
                    historical_cutoff=cutoff, sources=sources, records=records,
                    assumptions=assumptions, reviews=reviews, knowledge=knowledge, parser_version=VERSION)


def validate_packet(context, scope, cutoff):
    if not isinstance(context, dict) or context.get("asset_id") != scope["asset_id"]:
        raise ValueError("Контекст не соответствует активу")
    if context.get("access") not in ("private", "public"):
        raise ValueError("Не задана область доступа к пакету")
    if context.get("source_mode") not in ("stored_dossier", "closed_fixture"):
        raise ValueError("Неизвестный вид пакета")
    sources = context.get("sources", [])
    records = context.get("records", [])
    if not isinstance(sources, list) or not isinstance(records, list) or len(sources) > 4000 or len(records) > 20000:
        raise ValueError("Недопустимый размер пакета")
    if len(dump(context).encode()) > 4_000_000:
        raise ValueError("Превышен размер пакета")
    ids = set()
    as_of = stamp(cutoff, day_end=True) if cutoff else None
    for s in sources:
        if not s.get("id") or s["id"] in ids or not re.fullmatch(r"[a-f0-9]{64}", s.get("hash", "")):
            raise ValueError("Ошибочная версия источника")
        ids.add(s["id"])
        if s.get("access") not in ("public", "private") or (context["access"] == "public" and s["access"] != "public"):
            raise ValueError("Источник вне области доступа")
        if as_of and (stamp(s.get("available_at")) > as_of or stamp(s.get("captured_at")) > as_of):
            raise ValueError("Источник недоступен к срезу")
    if as_of and (not sources or not any(s.get("integrity") == "verified" for s in sources)):
        raise ValueError("Нет проверенного архивного материала")
    if as_of and context.get("source_mode") == "stored_dossier":
        supplied_cutoff = context.get("historical_cutoff")
        if not supplied_cutoff or stamp(supplied_cutoff, day_end=True) != as_of:
            raise ValueError("Нужен контекст, построенный на дату среза")
    record_ids = set()
    for r in records:
        if not r.get("id") or r["id"] in record_ids or r.get("domain") not in DOMAINS or r.get("source_id") not in ids:
            raise ValueError("Некорректная ссылка утверждения")
        record_ids.add(r["id"])
        if as_of and r.get("recorded_at") and stamp(r["recorded_at"]) > as_of:
            raise ValueError("Утверждение появилось после среза")
        if as_of and r.get("kind") in ("gate_review","attestation") and stamp(r.get("reviewed_at")) > as_of:
            raise ValueError("Заключение появилось после среза")
    a = context.get("assumptions")
    if a:
        if context["access"] == "public" and a.get("access") != "public":
            raise ValueError("Закрытые допущения в публичном пакете")
        if as_of and stamp(a.get("captured_at")) > as_of:
            raise ValueError("Предпосылка появилась после среза")
        if a.get("kind") == "route_threshold":
            threshold(a)
    for node in context.get("knowledge", []):
        if context["access"] == "public" and node.get("access") != "public":
            raise ValueError("Закрытый узел в публичном пакете")
        if as_of and stamp(node.get("recorded_at")) > as_of:
            raise ValueError("Узел принят после даты среза")
    for review in context.get("reviews", []):
        if context["access"] != "private" or (as_of and stamp(review.get("at")) > as_of):
            raise ValueError("Экспертная запись вне области доступа/среза")


def _number(value):
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value) or abs(value) > 1e15:
        raise ValueError("Требуется конечное число (до 10^15)")
    return Decimal(str(value))


def threshold(a):
    """Conservative bounds over an explicitly rectangular, jointly feasible set."""
    if a.get("joint_set") != "rectangular" or a.get("currency") != "RUB":
        raise ValueError("Для порога нужны прямоугольная область и RUB")
    intervals = []
    for key in ("discounted_volume_kpacks", "discounted_margin_krub_per_pack"):
        pair = a.get(key)
        if not isinstance(pair, list) or len(pair) != 2:
            raise ValueError("Требуются границы " + key)
        lo, hi = map(_number, pair)
        if lo > hi or (key == "discounted_volume_kpacks" and lo < 0):
            raise ValueError("Недопустимые границы " + key)
        intervals.append((lo, hi))
    upfront = _number(a.get("upfront_mrub"))
    fixed = _number(a.get("other_cost_mrub"))
    target = _number(a.get("threshold_mrub"))
    if min(upfront, fixed) < 0:
        raise ValueError("Затраты должны быть неотрицательными")
    values = [n*m for n in intervals[0] for m in intervals[1]]
    low, high = min(values)-upfront-fixed, max(values)-upfront-fixed
    gate = "below_threshold" if high < target else "meets_threshold" if low >= target else "straddles_threshold"
    return dict(method="rectangular_route_value/1", unit="million RUB", interval=[float(low), float(high)],
                threshold=float(target), status=gate, max_guaranteed_upfront_mrub=float(min(values)-fixed-target),
                model="V=N*m-other_cost-upfront", interpretation="conditional_on_declared_joint_set")


def domain_input(domain, scope, packet):
    records = sorted((r for r in packet["records"] if r["domain"] == domain), key=lambda x:x["id"])
    source_ids = {r["source_id"] for r in records}
    if domain == "identity":
        # A dossier's administrative link to a historical PDF identifies a
        # document, not clinical applicability. Identity reader reports both.
        sources = packet["sources"]
    else:
        sources = [s for s in packet["sources"] if s["id"] in source_ids]
    base = dict(version=VERSION, domain=domain, scope=scope, sources=sorted(sources, key=lambda x:x["id"]),
                records=records, access=packet["access"])
    if domain == "economics":
        base["assumptions"] = packet.get("assumptions")
        base["knowledge"] = [n for n in packet.get("knowledge",[]) if n["kind"] in ("ParameterBinding","Calculation")]
    elif domain == "clinical":
        base["knowledge"] = [n for n in packet.get("knowledge",[]) if n["kind"] == "ClaimVersion"]
    return base


def current_source(source):
    return source.get("integrity") == "verified" and source.get("status", "archived") == "archived"


def qualified_gate(record, domain, scope):
    return (record.get("domain") == domain and record.get("kind") == "gate_review"
            and record.get("scope") == scope and record.get("reviewer_role") == QUALIFIED_REVIEW[domain]
            and record.get("reviewer") and record.get("reviewed_at") and record.get("verifier")
            and record["verifier"] != record["reviewer"] and record.get("entailment") == "verified"
            and record.get("status") == "accepted" and record.get("polarity") == "supports"
            and record.get("predicate") == "route_gate" and isinstance(record.get("value"), bool)
            and bool(record.get("lineage")) and bool(record.get("locator")))


def evaluate(domain, data):
    sources = {s["id"]: s for s in data["sources"] if current_source(s)}
    checked = [r for r in data["records"] if r["source_id"] in sources and r.get("locator") and r.get("lineage")]
    observed = [r for r in checked if r.get("kind") == "observation" and r.get("status") == "source_verified"]
    base = dict(domain=domain, question=QUESTIONS[domain], state="unknown", evidence_ids=[],
                observation_ids=[r["id"] for r in observed], lineage=sorted({r["lineage"] for r in observed}),
                question_id="obligation."+domain, reason="no_scope_verified_support")
    if domain == "clinical":
        knowledge = data.get("knowledge",[])
        accepted = [r for r in checked if r.get("kind") == "admitted_claim_version" and r["status"] == "accepted"]
        contested = [r for r in checked if r.get("kind") == "admitted_claim_version" and r["status"] in ("contested","conflict","disputed")]
        base.update(admitted_claim_ids=sorted(r["id"] for r in accepted),contested_claim_ids=sorted(r["id"] for r in contested),
                    lineage=sorted({r["lineage"] for r in observed+accepted}),
                    inactive_claim_ids=sorted(n["id"] for n in knowledge if n["status"] not in ("accepted","conditional")),
                    observed_scope="source_population_only")
        if contested:
            return dict(base,state="disputed",reason="contested_clinical_claim",evidence_ids=base["contested_claim_ids"])
    if domain == "identity":
        ids = sorted({r["value"] for r in observed if r.get("predicate") == "trial_id" and isinstance(r["value"], str)})
        return dict(base, state="supported" if ids or sources else "unknown", trial_ids=ids,
                    evidence_ids=sorted(sources), reason="archived_dossier_links" if sources else "no_archived_observation")
    if domain == "economics":
        a = data.get("assumptions")
        knowledge = data.get("knowledge",[])
        base.update(binding_ids=[],
                    stale_financial_ids=[n["id"] for n in knowledge if n["status"] in ("stale","contested","withdrawn","superseded")],
                    unbound_calculation_ids=[n["id"] for n in knowledge if n["kind"]=="Calculation" and n.get("assessment_scope") != data["scope"]])
        eligible = [n for n in knowledge if n["kind"]=="Calculation" and n["status"] in ("conditional","accepted")
                    and n.get("assessment_scope")==data["scope"] and n.get("summary")]
        if not a:
            if eligible:
                calc = eligible[-1]
                bindings = {n["id"] for n in knowledge if n["kind"] == "ParameterBinding"}
                base["binding_ids"] = sorted(dep["parent"] for dep in calc.get("dependencies", [])
                                             if dep["relation"] == "derived_from" and dep["parent"] in bindings)
                return dict(base,state="conditional",reason="scoped_scenario_projection",calculation=calc["summary"],
                            decision_use="conditional_only",scenario_case=calc.get("case_id"),
                            method_version=calc.get("method_version"),calculation_id=calc["id"])
            return dict(base, reason="no_explicit_scenario")
        if a.get("kind") == "saved_projection":
            return dict(base, state="conditional", reason="one_year_projection_only", calculation=a["summary"],
                        decision_use="legacy_unbound_scenario_only",
                        projection_unit="RUB for sales and pv; packs for packs and carry",
                        assumption_id=a["revision_id"])
        if a.get("kind") == "route_threshold" and a.get("scope") == data["scope"]:
            calc = threshold(a)
            return dict(base, state="conditional", reason=calc["status"], calculation=calc, assumption_id=fingerprint(a))
        return dict(base, reason="incompatible_scenario_scope_or_method")
    # Only independently reviewed, source-linked, explicitly scoped gate
    # assessments can resolve feasibility. A registry study status cannot.
    eligible = [r for r in checked if qualified_gate(r, domain, data["scope"])]
    disputed = [r for r in checked if r.get("scope") == data["scope"] and r.get("predicate") == "route_gate"
                and r.get("status") == "disputed"]
    attributed = [r for r in checked if r.get("kind") == "attestation" and r.get("scope") == data["scope"]]
    if attributed:
        base["attributed_evidence_ids"] = sorted(r["id"] for r in attributed)
        base["attested_requirements"] = sorted({r["requirement"] for r in attributed})
    adverse = [r for r in attributed if r["value"] == "adverse"]
    if adverse:
        contested = any(r.get("gate_state") == "conflict" for r in adverse)
        return dict(base,state="disputed" if contested else "adverse_review",
                    evidence_ids=sorted(r["id"] for r in attributed),
                    reason="conflicting_attributed_attestations" if contested else "adverse_operator_attestation_requires_review")
    values = {r["value"] for r in eligible}
    refs = sorted(r["id"] for r in eligible+disputed)
    if disputed or len(values) > 1:
        return dict(base, state="disputed", evidence_ids=refs, reason="incompatible_scope_matched_reviews")
    if values:
        return dict(base, state="supported" if True in values else "blocked",
                    evidence_ids=refs, reason="verified_scoped_gate",
                    lineage=sorted({r["lineage"] for r in eligible}))
    return base


def decision(scope, results, domains):
    unresolved = [d for d in domains if results.get(d, {}).get("state") in (None, "unknown", "disputed", "adverse_review")]
    blockers = [d for d in domains if results.get(d, {}).get("state") == "blocked"]
    econ = results.get("economics", {})
    if econ.get("reason") != "meets_threshold" and "economics" not in unresolved:
        unresolved.append("economics")
    adverse_reviews = [d for d in domains if results.get(d,{}).get("state") == "adverse_review"]
    if blockers:
        disposition, reason = "defer_route", "route_blocked"
    elif adverse_reviews:
        disposition, reason = "defer_pending_expert", "adverse_operator_attestation"
    elif econ.get("reason") == "below_threshold":
        disposition, reason = "defer_route_under_scenario", "below_threshold"
    elif unresolved:
        disposition, reason = "request_expert", "awaiting_evidence_or_expert"
    else:
        disposition, reason = "shortlist_for_review", "conditional_checks_satisfied"
    return dict(scope=scope, disposition=disposition, stop_reason=reason, blockers=blockers, unresolved=unresolved,
                adverse_reviews=adverse_reviews, conditional=True, expert_release="pending", domain_results=results,
                revision_condition=[dict(domain=d, question=QUESTIONS[d]) for d in dict.fromkeys(blockers+unresolved)])
