"""Additive research-plan compiler. Preserve original compiler and exact source spans.
A restricted, explicit adapter translates discovery tasks into a typed portfolio plan;
unsupported semantics go to the legacy expert workflow, never silently dropped.
"""
import re, calendar, hashlib,json
from datetime import date,datetime,timedelta
from zoneinfo import ZoneInfo
import semantic_query as sem
import query_indications as qi
from semantic_lexicon import PRODUCTS
from portfolio_scope import OBLIGATIONS,DELIVERABLES
from query_live import EU_CODES

REGISTRIES={"US":"ctgov","EU":"ctis","JP":"jrct","CN":"cde","RU":"grls","CA":"canada","GB":"isrctn","KR":"cris","AU":"anzctr","IN":"ctri","BR":"rebec","DE":"drks"}
CORE=("US","EU","JP","CN")
NUM={"один":1,"одного":1,"одну":1,"два":2,"двух":2,"две":2,"три":3,"трех":3,"четыре":4,"четырех":4,"пять":5,"пяти":5,"шесть":6,"шести":6,"семь":7,"семи":7,"восемь":8,"восьми":8,"девять":9,"девяти":9,"десять":10,"десяти":10,"двенадцать":12,"двенадцати":12}
def digest(obj):return hashlib.sha256(json.dumps(obj,ensure_ascii=False,sort_keys=True,separators=(",",":"),allow_nan=False).encode()).hexdigest()
def today_date():return datetime.now(ZoneInfo("Europe/Moscow")).date()
def _period(q,r,today):
    # Current compiler still treats numeric months/years as 30/365 days.
    # Record one explicit calendar interpretation, not a second hidden filter.
    m=re.search(r"\b(?:последн\w*|last|past|за)\s+(?:последн\w*\s+)?(\d{1,4})\s*(месяц\w*|months?|год\w*|лет|years?)\b",q,re.I)
    start=date.fromisoformat(r["start"]);end=date.fromisoformat(r["end"])
    if m and end==today:
        months=int(m[1])*(12 if re.match(r"год|лет|year",m[2],re.I) else 1)
        ix=end.year*12+end.month-1-months
        y,mo=divmod(ix,12);mo+=1
        if y<1900:raise ValueError("Период до 1900 года не поддерживается.")
        start=date(y,mo,min(end.day,calendar.monthrange(y,mo)[1]))
        return start.isoformat(),end.isoformat(),"calendar_months_inclusive"
    return start.isoformat(),end.isoformat(),"compiler_inclusive"

def compile_plan(question,*,today=None,use_model=False):
    if not isinstance(question,str) or not 1<=len(question.strip())<=3000:raise ValueError("Введите запрос до 3000 символов.")
    day=date.fromisoformat(today) if isinstance(today,str) else today or today_date()
    q=question; rewrites=[]
    original=sem.compile_query(q,today=day,use_model=False)
    def sub(pattern,replacement,reason):
        nonlocal q
        def rep(m):
            v=replacement(m) if callable(replacement) else replacement
            rewrites.append({"before":m[0],"after":v,"reason":reason})
            return v
        q=re.sub(pattern,rep,q,flags=re.I)
    sub(r"\b(?:тр[её]х|три|3)\s+(?:национальн\w*\s+)?реестр\w*", "реестров США Японии Китая", "declared_three_registry_scope")
    all_reg=bool(re.search(r"\b(?:всех|все)\s+(?:национальн\w*\s+)?реестр\w*",q,re.I))
    if all_reg:sub(r"\b(?:всех|все)\s+(?:национальн\w*\s+)?реестр\w*", "реестров США ЕС Японии Китая", "all_configured_registries_expanded_in_typed_plan")
    sub(r"\b("+ "|".join(NUM)+r")\s+(?=(?:месяц\w*|недел\w*|дн\w*|день|год\w*|лет)\b)",lambda m:str(NUM[m[1].casefold().replace("ё","е")])+" ","number_word_period")
    # Only the broad portfolio union; no rewrite of "small molecules" or named subtypes.
    broad_union=bool(re.search(r"(?<!малые )(?<!малых )\bмолекул\w*\s+(?:и|или)\s+клеточн\w*\s+(?:терапевтическ\w*\s+)?(?:продукт\w*|препарат\w*)",q,re.I))
    if broad_union:
        sub(r"(?<!малые )(?<!малых )\bмолекул\w*\s+(?:и|или)\s+клеточн\w*\s+(?:терапевтическ\w*\s+)?(?:продукт\w*|препарат\w*)","препараты","explicit_broad_molecule_cell_union_preserved")
    sub(r"\bклеточн\w*\s+препарат\w*","клеточные продукты","controlled_modality_alias")
    # The commercial requirement is typed explicitly in all portfolio requests;
    # normalize only the exact plain-language formula known to be equivalent.
    sub(r"\bоцени(?:те)?\s+(?:их\s+)?перспективность\s+(?:для\s+)?рынк\w*\s+(?:РФ|России)\b","","commercial_obligation_explicit_RU_retained_in_plan")
    compiled=sem.compile_query(q,today=day,use_model=use_model)
    r=compiled["retrieval"]
    source_codes=list(dict.fromkeys(r.get("countries",[])))
    explicit_country=any(c.get("kind")=="country" and c.get("polarity")=="include" for c in compiled["constraints"])
    ids=[v for v in r.get("identifiers",[]) if re.fullmatch(r"NCT\d{8}",v)]
    explicit_sites=bool(re.search(r"\b(?:площадк\w*|мест[ао]\s+проведения|recruitment sites|trial sites)\b",question,re.I))
    registries=list(REGISTRIES) if all_reg else source_codes if explicit_country else ["US"] if ids else list(CORE)
    sites=source_codes if explicit_sites else []
    if explicit_sites:
        registries=["US"];sites=[k for c in sites for k in (EU_CODES if c=="EU" else [c])]
    start,end,basis=_period(q,r,date.fromisoformat(compiled["as_of"]))
    issues=[{"text":x["text"],"reason":x["reason"]} for x in compiled["unresolved"]]
    if len(r.get("conditions",[]))>1:issues.append({"reason":"multiple_indications_need_separate_jobs"})
    if r.get("trial_names"):issues.append({"reason":"named_trial_acronym_requires_exact_NCT_or_legacy_resolution"})
    if r.get("clinical_qualifiers") or r.get("exclusions") or r.get("compound_exclusions") or r.get("cell_origin") or r.get("phase_combinations"):
        issues.append({"reason":"advanced_predicates_require_existing_scope_verifier"})
    if len(ids)!=len(r.get("identifiers",[])):issues.append({"reason":"non_NCT_identifier_requires_native_source"})
    if any(c not in REGISTRIES for c in registries):issues.append({"reason":"registry_not_configured"})
    if r.get("market_countries")!=["RU"]:issues.append({"reason":"commercial_scope_not_RU"})
    if r.get("regulatory_action") not in (None,"","any") or r.get("event_classes")==["regulatory"]:
        issues.append({"reason":"regulatory_action_specific_use_existing_specialist"})
    if r.get("event_classes")==["publication"] or "publication" in r.get("event_classes",[]):issues.append({"reason":"publication_window_requires_specialist"})
    mods=r.get("modalities",[])
    if "gene" in mods:
        issues.append({"reason":"gene_modality_not_yet_supported_in_portfolio_projection"})
    if r.get("products") and len(r["products"])>1 and r.get("product_logic")=="all":
        issues.append({"reason":"combination_requirement_requires_legacy_scope_verifier"})
    conditions=r.get("conditions",[])
    products=r.get("products",[])
    if not (conditions or products or ids or r.get("mechanisms") or r.get("classes") or r.get("targets")):issues.append({"reason":"need_controlled_disease_product_class_or_NCT"})
    explicit_date=any(c.get("kind")=="period" for c in compiled["constraints"])
    if ids and not explicit_date:start="1900-01-01"
    event_map={"last_update":"updated","updated":"updated","first_posted":"first_posted","registered":"first_posted","results_posted":"results_posted","result_posted":"results_posted"}
    if r.get("date_field_explicit"):
        field=event_map.get(r.get("date_field"))
        events=[field] if field else []
        if not events:issues.append({"reason":"date_field_unsupported"})
    elif r.get("require_results"):events=["results_posted"]
    else:events=["first_posted","updated","results_posted"]
    as_of=compiled["as_of"]
    plan={"schema":"universal-research-plan/1","question":question,"compiler_question":q,
        "original_compiler":original,"compiled":compiled,"rewrite_receipts":rewrites,
        "status":"needs_review" if issues else "admitted","issues":issues,
        "subject_type":"study" if ids else "product" if products else "class" if (r.get("mechanisms") or r.get("classes") or r.get("targets")) else "disease",
        "condition":conditions[0] if conditions else "",
        "products":products,"identifiers":ids,"registries":registries,"sites":sites,
        "mechanisms":r.get("mechanisms",[]),"classes":r.get("classes",[]),"targets":r.get("targets",[]),"specific_modalities":mods,
        "modalities":["molecule","cell"] if broad_union or not mods else list(dict.fromkeys("cell" if x in ("cell","car_t","car_nk","til") else "molecule" for x in mods)),
        "phases":r.get("phases",[]),"events":events,"start":start,"end":end,"as_of":as_of,
        "period_basis":basis,"market":"RU","market_requested":True,
        "forecast_horizon":None,"obligations":OBLIGATIONS[:],"deliverables":DELIVERABLES[:],
        "registry_semantics":"source_jurisdiction_not_site","screening_semantics":"treatment; experimental role; unresolved retained separately",
        "explicit_date":explicit_date,"evidence_window":"observed versions available by as_of; earlier evidence allowed with separate provenance",
        "notes":["Источники реестров отделены от стран площадок.","План отражает только доступные возможности нового контура. Дополнительные ограничения не теряются.",
                 "Все показатели включают происхождение и статус. Экономические рекомендации требуют подтвержденных исходных данных."]}
    plan["plan_sha256"]=digest(plan)
    return plan

def validate_plan(plan):
    if not isinstance(plan,dict) or plan.get("schema")!="universal-research-plan/1" or plan.get("status")!="admitted":raise ValueError("План требует уточнения или специализированного маршрута.")
    if plan.get("plan_sha256")!=digest({k:v for k,v in plan.items() if k!="plan_sha256"}):raise ValueError("Измененный план.")
    if not sem.validate(plan["compiled"])["valid"]:raise ValueError("Невалидный семантический контракт.")
    if not date.fromisoformat(plan["start"])<=date.fromisoformat(plan["end"])<=date.fromisoformat(plan["as_of"]):raise ValueError("Некорректный период.")
    return plan
