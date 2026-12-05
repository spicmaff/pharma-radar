"""Typed composition of selection, knowledge cutoffs and requested analyses.

Deterministic source spans are the authority. Model suggestions are not consumed.
An output obligation is retained verbatim and is never an evidence claim.
"""
from __future__ import annotations
from copy import deepcopy
from datetime import date, datetime
import re
import semantic_dates as dates

VERSION = "semantic-composition/1.3"
DATE = dates.DATE
QUALIFIERS = (
    ("population","hf_preserved_ef",r"HFpEF|(?:heart failure with )?preserved (?:left ventricular )?ejection fraction|сохраненн\w* фракци\w* выброса"),
    ("population","hf_reduced_ef",r"HFrEF|(?:heart failure with )?reduced (?:left ventricular )?ejection fraction|сниженн\w* фракци\w* выброса"),
    ("therapy_setting", "maintenance", r"поддерживающ\w*\s+терап\w*|maintenance(?:\s+(?:therapy|treatment))?"),
    ("sensitivity", "platinum_sensitive", r"платин(?:о)?[- ]?чувствительн\w*|platinum[- ]sensitive"),
    ("sensitivity", "platinum_resistant", r"платин(?:о)?[- ]?резистентн\w*|platinum[- ]resistant"),
    ("disease_course", "recurrent", r"рецидив(?:ирующ\w*|н\w*)|recurrent|relapsed|(?<!non[-‐‑–—])relapsing"),
    ("disease_course", "refractory", r"рефрактерн\w*|refractory"),
    ("histology", "serous", r"серозн\w*|serous"),
    ("histology", "aggressive", r"агрессивн\w*|aggressive"),
    ("histology", "low_grade", r"низкозлокачественн\w*|низк\w*\s+степен\w*\s+злокачественност\w*|low[- ]grade"),
    ("disease_stage", "metastatic", r"метастатическ\w*|metastatic"),
    ("disease_stage", "advanced", r"распространенн\w*|advanced"),
    ("disease_stage", "chronic_phase", r"хроническ\w*\s+фаз\w*|chronic[- ]phase"),
    ("population", "mild_to_moderate", r"легк\w*\s+(?:и|или)\s+умеренн\w*|mild[- ]to[- ]moderate"),
    ("population", "moderate_to_severe", r"умеренн\w*\s+(?:и|или)\s+тяжел\w*(?:\s+активност\w*)?|moderate[- ]to[- ]severe"),
    ("population", "essential_hypertension", r"эссенциальн\w*|(?:essential|primary)\s+hypertension"),
    # Literal overexpression wording is a cohort predicate only. It never
    # asserts an assay cutoff, product identity, clinical effect, or HER2-low.
    ("biomarker", "HER2_positive", r"HER2\s*[- ]?\s*(?:положительн\w*|positive)|HER2\s*\+(?!\w)|(?<!non[-‐‑–—])HER2(?:/neu)?[- ]overexpressing|(?:carcinomas?|tumou?rs?|cancers?)\s+(?:(?:that|which)\s+)?overexpress(?:ed|es)?\s+(?:the\s+)?HER2(?:/neu)?"),
    ("biomarker", "HER2_negative", r"HER2\s*[- ]?\s*(?:отрицательн\w*|negative)|HER2\s*-(?!\w)"),
    ("cell_origin", "autologous", r"аутологичн\w*|autologous"),
    ("cell_origin", "allogeneic", r"аллогенн\w*|allogeneic"),
    ("previous_therapy", "previously_treated", r"ранее\s+леченн\w*|previously[- ]treated|pretreated"),
    ("previous_therapy", "interferon_failure", r"после\s+неудач\w*\s+интерферон\w*|(?:after\s+)?(?:failure\s+of\s+(?:treatment\s+with\s+)?interferon(?:[- ](?:alfa|alpha))?|interferon[- ](?:resistant|refractory))|(?:treatment|therapy)\s+with\s+interferon(?:[- ](?:alfa|alpha))?\s+(?:had|has)\s+failed"),
    ("previous_therapy", "trastuzumab_exposed", r"после\s+(?:(?:лечени\w*|терапи\w*)\s+)?трастузумаб\w*|(?:after|prior|previous)\s+(?:(?:therapy|treatment)\s+with\s+)?trastuzumab"),
    ("trial_design", "randomized", r"рандомиз\w*|randomi[sz]ed"),
    ("trial_design", "placebo_controlled", r"плацебо[- ]контрол\w*|placebo[- ]controlled"),
    ("trial_design", "double_blind", r"двойн\w*\s+слеп\w*|double[- ]blind"),
)
OUTPUT_START = re.compile(
    r"^(?:для\s+кажд\w*\s+)?(?:сопостав\w*|отдел\w*|перечисл\w*|оцен\w*|собер\w*|свяж\w*|"
    r"сформулир\w*|воспроизвед\w*|объясн\w*|вывед\w*|укаж\w*|"
    r"восстанов\w*|определ\w*|обосн\w*|установ\w*|раздел\w*|пересчит\w*|рассчит\w*|вычисл\w*|провер\w*|compare|separate|"
    r"list|explain|report|reproduce|quantify|justify|identify|calculate|evaluate|assess)\b", re.I)
OUTPUT_PATTERNS = (
    ("comparative_effect", r"превосходит|\bNNT\b|относительн\w*\s+эффект|сравнительн\w*\s+(?:эффект|эффективност)|comparative\s+(?:effect|efficacy)|\bHR\b|\bRR\b|\bOR\b"),
    ("safety", r"безопасност|нежелательн|тяжел\w*\s+риск|safety|adverse|toxicit"),
    ("commercial_assumptions", r"флакон|упаковк|себестоимост|расход|NPV|коммерч|инвестици|выручк|цен[ыау]|дол[ией]|рынк|market|commercial|revenue|price"),
    ("manufacturing", r"производств|промышленн|пациентск\w*\s+поток|manufactur|CMC"),
    ("regulatory_identity", r"\bINN\b|\bBLA\b|бренд|первоначальн\w*\s+показан|путь\s+одобрен|regulatory|approval|регуляторн"),
    ("identity", r"идентичност|идентифиц|same_asset|distinct_product|identity"),
    ("evidence_gaps", r"измен\w*\s+решен|пересмотр|дальнейш\w*\s+(?:провер|исслед)|услови|предел|ограничен|границ|отсутств|не\s+устанавлива|uncertain|evidence\s+gaps|limitations"),
    ("endpoints", r"конечн\w*\s+точк\w*|\bPFS\b|\bOS\b|\bORR\b|частот\w*\s+ответ|длительност|исход|знаменател|доз[аы]|полнот\w*\s+наблюден|endpoint|denominator|response|survival"),
    ("primary_sources", r"первичн\w*\s+(?:публикаци|сведени|стать|исслед|источник)|исходн\w*\s+(?:регуляторн|документ)|primary|source|источник|документ"),
    ("indication_expansion", r"нов\w*\s+показан|new\s+indication"),
)
HARD_INTRO = re.compile(r"\b(?:только|исключ\w*|кроме|without|excluding|except|only|не\s+включ\w*)\b", re.I)

# These organizations are discourse context, not a medical selector or an
# assertion of ownership.  A name is covered only in an analytical question;
# its exact source text is retained as a commercial obligation.
ORGANIZATIONS = ("Merck", "Pfizer", "Novartis", "Roche", "GSK", "GlaxoSmithKline",
                 "Sanofi-aventis", "Warner-Lambert", "Centocor", "AHP", "Interneuron",
                 "Johnson & Johnson", "J&J", "Genentech", "Amgen", "Bayer", "AstraZeneca")
ANALYTIC_QUESTION = re.compile(r"^(?:Каков\w*|Какие|Каких|Насколько|Достаточно\s+ли|Что\s+(?:известно|неизвестно)|What|How|Which|Whether)\b", re.I)
SCOPE_ANCHOR = re.compile(
    r"\b(?:только|исключ\w*|кроме|вне|outside|without|excluding|except|only|не\s+включ\w*)\b|"
    r"\b(?:у|среди|для|на|с\s+учетом|учитывая)\s+(?:[\w-]+\s+){0,3}(?:пациент\w*|больн\w*|людей|беремен\w*|дет\w*|взросл\w*|женщин\w*|мужчин\w*)\b|"
    r"\b(?:в|для)\s+популяци\w*\b|\b(?:в|во|in|within)\s+(?:стран\w*|регион\w*|город\w*|countr\w*|region\w*|cit(?:y|ies))\b|"
    r"\b(?:in|among|for|including)\s+(?:[\w-]+\s+){0,3}(?:patients?|people|children|adults?|women|men|pregnan\w*)\b|"
    r"\bпри\s+(?!совместн\w*\s+применени\w*)|\b(?:aged?|возраст\w*|старше|младше)\s*\d|"
    r"\b(?:с|with)\s+(?:мутаци\w*|mutation\w*|биомаркер\w*|biomarker\w*)\b|"
    r"\b(?:рандомиз\w*|randomi[sz]ed|плацебо[- ]контрол\w*|placebo[- ]controlled|двойн\w*\s+слеп\w*|double[- ]blind)\b|"
    r"\b(?:в|во|in|within|from)\s+(?-i:[А-ЯA-Z])[\w-]+\b|"
    r"\b(?:за|в|с|до|после|на|in|during|from|since|until|through|before|after|on)\s+(?:"+DATE+r"|"+dates.YEAR+r")(?!\w)", re.I)


# Output vocabulary is consumed phrase by phrase. Arbitrary words inside an
# analytical sentence still pass through the ordinary unknown-constraint gate.
ANSWER_CUE = re.compile(
    r"\b(?:как(?:ой|ая|овы|ова|ое)|можно ли|значит ли|позволяют ли|распространяется ли|"
    r"был[аи]? ли|найди|сопоставьте|установи(?:те)?|рассчитай(?:те)?|оцени(?:те)?|"
    r"используй(?:те)?|различайте|объясни(?:те)?|проверь(?:те)?|дай(?:те)?|укажи(?:те)?)\b", re.I)
ANSWER_TERM = re.compile(
    r"\b(?:популяци\w*|режим\w*|конечн\w*\s+точк\w*|длительност\w*|"
    r"эффект\w*|относительн\w*|численност\w*|групп\w*|наблюдени\w*|первичн\w*|"
    r"сердечно[-‐‑–]сосудист\w*\s+событи\w*|количественн\w*|контрольн\w*\s+групп\w*|"
    r"публикаци\w*|сведени\w*|NCT|NNT|инструкци\w*|сравнительн\w*|"
    r"показани\w*|регуляторн\w*\s+статус\w*|этап\w*\s+одобрен\w*|способ\w*\s+введени\w*|"
    r"рекомендаци\w*\s+CHMP|разрешени\w*\s+Еврокомисси\w*|"
    r"свобод\w*\s+действи\w*\s+по\s+патент\w*|готовност\w*\s+к\s+локальн\w*\s+производств\w*|"
    r"инвестиционн\w*\s+привлекательност\w*|годов\w*\s+выручк\w*|одобрен\w*|NPV|CAPEX|OPEX|"
    r"расход\w*|доз[аыуе]|введени\w*|флакон\w*|упаков\w*|остатк\w*|вывод\w*|"
    r"данн\w*|вопрос\w*)\b", re.I)
ANSWER_GRAMMAR = re.compile(
    r"\b(?:како[йеюя]|каков\w*|как[ие][ех]?|у\s+какой|"
    r"на\s+основании\s+этих\s+двух\s+исследований|другого|одного\s+препарата|"
    r"превосходит|относительно|можно\s+ли|значит\s+ли\s+это|позволяют\s+ли|заключить|что|"
    r"исследовали|используй(?:те)?|установи(?:те)?|найди|вычислить|сопоставьте|"
    r"был[аи]?\s+ли|сведениям|проект\w*|локальному|доступная|когорта|проникновение|"
    r"себестоимость|сроки\s+запуска|ставка\s+дисконтирования|не\s+заданы|"
    r"дай(?:те)?|обоснованн\w*|посчитать|надо|собрать|имеет|"
    r"на\s+введение|число|введ[её]нные\s+мг|рассчитай(?:те)?|"
    r"по\s+инструкции|данные\s+на|цена|возраст|даты|различайте|статус|"
    r"сведения|объясни(?:те)?|допустимы|ещ[её]|выяснить)\b",re.I)
SCENARIO_TERM = re.compile(
    r"\b(?:на\s+одного\s+пациента\s+массой\s+\d+(?:[.,]\d+)?\s+кг|"
    r"\d+\s+(?:полн\w*\s+)?(?:\d+[-‐‑–]дневн\w*\s+)?цикл\w*|масса\s+постоянна|"
    r"дозы\s+не\s+снижаются|пропусков\s+нет|остатки\s+одноразовых\s+флаконов\s+"
    r"не\s+используются\s+повторно(?:\s+и\s+между\s+пациентами\s+не\s+делятся)?|"
    r"денежную\s+стоимость\s+без\s+цены\s+не\s+рассчитывай(?:те)?)\b",re.I)

def _analysis_parts(q, start, end, protected_spans=()):
    """Mask output grammar, but keep clinical population/exclusion clauses.

    A request to compute or discuss a result does not license swallowing an
    unknown population.  Protected tails continue through the local clause;
    all original text also remains in the obligation.
    """
    fragment = q[start:end]
    # Existing typed geography/phase spans are supplied by the compiler before
    # output grammar is removed. Keeping these exact spans avoids a second,
    # divergent country lexicon in the composer.
    protected = [(max(start,a),min(end,b)) for a,b in protected_spans
                 if max(start,a)<min(end,b)]
    for match in SCOPE_ANCHOR.finditer(fragment):
        stop = re.search(r"[;.!?]", fragment[match.end():])
        b = start + (match.end() + stop.start() if stop else len(fragment))
        protected.append((start + match.start(), b))
    if not protected:
        return [(start, end)]
    covered = []
    cursor = start
    for a, b in sorted(protected):
        if cursor < a:
            covered.append((cursor, a))
        cursor = max(cursor, b)
    if cursor < end:
        covered.append((cursor, end))
    return covered


def source(q, a, b):
    return {"start": a, "end": b, "text": q[a:b]}


def _overlap(span, spans):
    return any(max(span[0], a) < min(span[1], b) for a, b in spans)


def _sentences(q):
    start = 0
    for m in re.finditer(r"[.!?](?=\s|$)", q):
        if m.start() and q[m.start()-1].isdigit() and m.end() < len(q) and q[m.end():m.end()+1].isdigit():
            continue
        yield start, m.end()
        start = m.end()
        while start < len(q) and q[start].isspace():
            start += 1
    if start < len(q):
        yield start, len(q)


def _cutoff(q, reference, explicit):
    intro = (r"(?:по\s+состоянию\s+на|на(?:\s+дату)?|as\s+of|"
             r"доступн\w*\s+по|по\s+данным\s*,?\s*(?:доступным\s+к|опубликованным\s+не\s+позднее))")
    matches = list(re.finditer(r"\b" + intro + r"\s+(" + DATE + r")(?!\w)", q, re.I))
    partial = list(re.finditer(r"\b" + intro + r"\s+(" + dates.MONTH + r"\s+" + dates.YEAR + r")(?!\w)", q, re.I))
    if not matches:
        return None, [m.span() for m in partial], [
            {"text":m.group(),"reason":"knowledge_cutoff_requires_calendar_day","source":source(q,*m.span())}
            for m in partial]
    values, errors = [], []
    for m in matches:
        text = m.group(1)
        try:
            value = dates.parse_day(text)
        except ValueError:
            errors.append({"text": m.group(), "reason": "invalid_knowledge_cutoff", "source": source(q,*m.span())})
            continue
        values.append(value)
        if value > reference or (explicit and value != reference):
            errors.append({"text": m.group(), "reason": "knowledge_cutoff_conflicts_with_as_of", "source": source(q,*m.span())})
    if len(set(values)) > 1:
        errors.append({"text": q, "reason": "multiple_knowledge_cutoffs", "source": source(q,0,len(q))})
    errors.extend({"text":m.group(),"reason":"knowledge_cutoff_requires_calendar_day","source":source(q,*m.span())} for m in partial)
    return (min(values) if values else None), [m.span() for m in matches+partial], errors


def compose(q, entities, reference, *, explicit_as_of=False, protected_spans=()):
    """Return a source-aligned selector plus typed, non-executable obligations."""
    qfold = q.replace("ё", "е")
    cutoff, cutoff_spans, errors = _cutoff(q, reference, explicit_as_of)
    spans, analysis_only, obligations = [], [], []
    for m in re.finditer(r"\bне\s+(?:исключ\w*|только|без)\b|\b(?:do\s+not\s+exclude|not\s+(?:only|without)|no\s+more\s+than)\b",q,re.I):
        errors.append({"text":m.group(),"reason":"double_negation_requires_explicit_scope","source":source(q,*m.span())})
    intent = "dossier"
    if re.search(r"same_asset|distinct_product|отношени\w*\s+между|identity\s+(?:relation|review)", q, re.I):
        intent = "identity_review"
    elif re.search(r"^(?:(?:на|as of)\s+[^ ]+\s+)?(?:сравн\w*|сопостав\w*|compare)\b", q, re.I):
        intent = "comparison"
    elif re.search(r"найд\w*\s+все|find\s+all|все\s+(?:первоначальн|первые)\w*\s+одобрен", q, re.I):
        intent = "discovery"
    def obligation(a, b, fallback="requested_analysis", cover=True, kind=None):
        fragment = q[a:b]
        kinds = [kind] if kind else [value for value, pattern in OUTPUT_PATTERNS if re.search(pattern, fragment.replace("ё","е"), re.I)] or [fallback]
        for value in kinds:
            obligations.append({"id": "o"+str(len(obligations)+1), "kind": value, "text": fragment,
                                "source": source(q,a,b), "source_question": q})
        if cover:
            spans.append((a,b))
    def analysis_fragment(a, b, fallback="requested_analysis", kind=None):
        obligation(a,b,fallback=fallback,cover=False,kind=kind)
        parts = _analysis_parts(q,a,b,protected_spans)
        spans.extend(parts)
        analysis_only.extend(parts)
    from course_question import standard_course_question
    stated_products = [q[e["source"]["start"]:e["source"]["end"]] for e in entities
                       if e["kind"] == "product" and e.get("polarity", "include") == "include"]
    if len(set(stated_products)) == 1 and standard_course_question(q, stated_products):
        obligation(0, len(q), kind="commercial_assumptions")
    trial_terms=named_trials(q)
    spans.extend((v['start'],v['end']) for v in trial_terms)
    if len({v['text'] for v in trial_terms})>1 and re.search(r'сравн\w*|сопостав\w*|превосходит|эффективнее|superior|compare',q,re.I):
        intent='comparison'
        obligation(0,len(q),fallback='comparative_effect',cover=False)
        # These are user-reported historical results to verify, never input
        # observations for effect calculations or a common-comparator ranking.
        if list(trial_product_mentions(q)):
            for m in re.finditer(r'\b(?:медиана\s+общей\s+выживаемости|median\s+overall\s+survival|'
                                 r'\d+(?:[.,]\d+)?\s+(?:месяц\w*|months?)|для\s+всех\s+рандомизированных\s+пациентов|'
                                 r'эффективнее|из\s+этого|выбрать|более\s+привлекательный|у)\b',q,re.I):
                spans.append(m.span())
                if re.match(r'для всех рандомизированных',m.group(),re.I):
                    analysis_only.append(m.span())
    if trial_terms:
        for m in re.finditer(r"\b(?:какие\s+результаты|что)\s+показал[аои]?\b", q, re.I):
            obligation(*m.span(), kind="endpoints")
            obligation(*m.span(), kind="primary_sources", cover=False)
        # The source check must independently bind this name; it never aliases
        # the name to an NCT before discovery.
        for v in trial_terms:obligation(v['start'],v['end'],fallback='identity',cover=False)
    for m in re.finditer(r'\b(?:find\s+all\s+(?:trials|studies)|найд\w*\s+все\s+(?:исследован\w*|испытани\w*))\b',q,re.I):
        obligation(*m.span(),fallback='requested_analysis')
    has_subject=bool(trial_terms) or any(e['kind'] in ('trial','product') for e in entities)
    if has_subject and re.search(r'одобрен\w*|регуляторн\w*|FDA|EMA',q,re.I):
        # Parenthetical spellings are hypotheses for source verification, never
        # additional products in a regimen or automatic equivalence evidence.
        for entity in entities:
            if entity['kind']!='product':continue
            b=entity['source']['end']
            m=re.match(r'\s*\(\s*([A-Za-z][A-Za-z -]{2,50}(?:,\s*[A-Za-z][A-Za-z -]{2,40})?)\s*\)',q[b:])
            if m and not any(e['source']['start']>=b and e['source']['end']<=b+m.end() for e in entities):
                obligation(b,b+m.end(),fallback='identity')
    # Generalizability is an output question. Its stated target population
    # must not be used as the population that was actually enrolled.
    for m in re.finditer(r'\b(?:распространяется|применим)\s+ли\s+(?:он|результат)\s+(?:напрямую\s+)?'
                         r'(?:на|к)\s+(?:людей|людям|пациентов|пациентам)\s+'
                         r'(?:с|без)\s+(?:[\w-]+\s+){0,8}[\w-]+(?=\?)',q,re.I):
        if has_subject and not re.search(r'\b(?:только|кроме|исключ\w*|найди\w*)\b',m.group(),re.I):
            obligation(*m.span(),fallback='evidence_gaps')
            analysis_only.append(m.span())
    scientific=has_subject and ANSWER_CUE.search(q) and ANSWER_TERM.search(q)
    if scientific:
        # Keep each complete sentence (including user assumptions and limits)
        # available to downstream task dispatch; these are never observations.
        for a,b in _sentences(q):
            fragment=q[a:b]
            if ANSWER_CUE.search(fragment) or ANSWER_TERM.search(fragment) or SCENARIO_TERM.search(fragment):
                obligation(a,b,cover=False)
                for pattern in (ANSWER_TERM,ANSWER_GRAMMAR,SCENARIO_TERM):
                    spans.extend((a+m.start(),a+m.end()) for m in pattern.finditer(fragment))
    # Research instructions are not source-selection Boolean expressions. Route
    # only bounded, completely recognized instruction fragments; unknown tails,
    # clinical alternatives and new population restrictions stay in the selector.
    instruction_patterns = (
        (r"\b(?:Если|If)\s+(?:(?:документальн\w*\s+)?(?:основани\w*|данн\w*|доказательств\w*)\s+недостаточно|(?:the\s+)?(?:evidence|data)\s+(?:is|are)\s+insufficient)\s*,\s*(?:воздерж\w*\s+от\s+прогноз\w*|abstain\s+from\s+(?:a\s+)?(?:prediction|forecast)(?:ing)?)\b", "evidence_gaps"),
        (r"\bНе\s+превраща\w*\s+(?:оценк\w*\s+(?:привлекательност\w*|потенциал\w*)|скоринг|рейтинг)\s+в\s+вероятност\w*\b|\bDo\s+not\s+(?:convert|turn)\s+(?:an?\s+|the\s+)?(?:attractiveness|potential|ranking|score)(?:\s+score)?\s+into\s+(?:a\s+)?probability\b", "evidence_gaps"),
        (r"\b(?:Сохрани\w*|Сохранит\w*)\s+(?:дат[уы]|временн\w*\s+границ\w*|клиническ\w*\s+област\w*)(?:\s+и\s+(?:дат[уы]|временн\w*\s+границ\w*|клиническ\w*\s+област\w*))*\b|\b(?:Preserve|Keep)\s+(?:the\s+)?(?:date|clinical\s+scope|time\s+boundary)(?:\s+and\s+(?:the\s+)?(?:date|clinical\s+scope|time\s+boundary))*\b", "requested_analysis"),
        (r"\b(?:выдели\w*|обознач\w*)\s+безопасност\w*(?:\s+и\s+(?:необходим\w*\s+)?уточнени\w*)?\b|\b(?:Highlight|Report)\s+safety(?:\s+and\s+(?:necessary\s+)?clarifications?)?\b", "safety"),
        (r"\b(?:исследуй\w*|изучи\w*|разбери\w*|оцените|оцени)\s+программ\w*\b", "requested_analysis"),
        (r"\bпо\s+направлению\b", "requested_analysis"),
    )
    for pattern,kind in instruction_patterns:
        for m in re.finditer(pattern,q,re.I):
            analysis_fragment(*m.span(),kind=kind)
    # Company names are retained verbatim as unverified commercial context only
    # inside an explicit company ... indication frame, never added as aliases.
    organization_word=r"[A-ZА-ЯЁ][A-Za-zА-Яа-яЁё0-9&’'‐‑–—-]*"
    for m in re.finditer(r"\bкомпании\s+([^.!?;]{1,400}?)\s+(?=по\s+направлению\b)",q,re.I):
        body=m.group(1)
        reduced=re.sub(r"\(\s*альянс\s+с\s+", "(",body,flags=re.I)
        reduced=re.sub(organization_word,'@',reduced)
        residual=re.sub(r"\b(?:и|and)\b|[\s@&/(),]","",reduced)
        balanced=body.count('(')==body.count(')')
        represented=any(_overlap(m.span(),[(e['source']['start'],e['source']['end'])]) for e in entities)
        protected=_overlap(m.span(),protected_spans)
        if '@' in reduced and not residual and balanced and not represented and not protected:
            analysis_fragment(*m.span(),kind='commercial_assumptions')
    decision_head=(r"(?:Какое|Каково|Какой|Какие)\s+(?:направление\s+)?"
                   r"(?:(?:первого|первое|следующего|следующее|существенного|существенное|дальнейшего|дальнейшее)\s+)*"
                   r"(?:действи[ея]|решени[ея])\s+(?:(?:компании|программы)\s+)?"
                   r"(?:(?:в|на)\s+(?:следующ\w*|ближайш\w*)\s+\d+\s+(?:месяц\w*|год\w*|лет|дн\w*)\s+)?"
                   r"(?:обоснованно\s+)?(?:ожидать|прогнозировать|предположить)\s*:")
    decision_action=(r"\b(?:продвижение|продолжение|прекращение|развитие)(?:\s+(?:программы|разработки))?\b|"
                     r"\b(?:лицензирование|регуляторная\s+подача|запуск|вывод)\b")
    for a,b in _sentences(q):
        fragment=q[a:b];m=re.match(r"\s*"+decision_head+r"(?P<actions>.+?)[.!?]?\s*$",fragment,re.I)
        if m:
            actions=m.group('actions')
            reduced=re.sub(decision_action,'@',actions,flags=re.I)
            residual=re.sub(r"\b(?:или|либо|и)\b|[\s@(),/;]","",reduced)
            if reduced.count('@')>=2 and not residual and actions.count('(')==actions.count(')'):
                analysis_fragment(a,b,kind='commercial_assumptions')
    # The anaphor 'this date' can reference one explicit cutoff, never an
    # implicit clock or one arbitrarily chosen date in a multi-date request.
    source_instruction=(r"\b(?:Используй\w*|Используйте)\s+(?:только\s+)?(?:сведения|данные|источники|публикации)\s*,?\s*"
                        r"(?:опубликованн\w*|доступн\w*)\s+не\s+позднее\s+этой\s+даты\b")
    for m in re.finditer(source_instruction,q,re.I):
        try:bound=cutoff is not None and not errors and {dates.parse_day(v.group()) for v in dates.day_mentions(q)}=={cutoff}
        except ValueError:bound=False
        obligation(*m.span(),kind='knowledge_cutoff')
        if bound:analysis_only.append(m.span())
        else:errors.append({'text':m.group(),'reason':'source_cutoff_reference_requires_one_explicit_date','source':source(q,*m.span())})
    # The existing temporal parser must still see the literal relation and date.
    # Covering source-policy grammar does not remove it from the selector.
    for m in re.finditer(r"\b(?:опубликованн\w*|доступн\w*)\s+не\s+позднее\s+"+DATE+r"(?!\w)",q,re.I):
        obligation(*m.span(),kind='knowledge_cutoff')
    for index,(a,b) in enumerate(_sentences(q)):
        text = q[a:b].strip()
        output = bool(index and (OUTPUT_START.search(text) or ANALYTIC_QUESTION.search(text) or
                      re.match(r"найд\w*\s+(?:первичн|исходн)\w*\s+(?:исслед|документ|стать)",text,re.I)))
        process_guard = bool(re.match(r"Не\s+(?:подменя\w*|вычисля\w*|смешива\w*|заменя\w*|приписыва\w*)\b|Do\s+not\s+(?:infer|invent|calculate|replace|conflate)\b",text,re.I))
        response_policy = bool(re.match(r"Если\b.+\bверни\w*\b|If\b.+\breturn\b",text,re.I))
        if output or process_guard or response_policy:
            analysis_fragment(a,b)
        elif re.fullmatch(r"Не\s+использ\w*\s+позднейш\w*\s+данн\w*[.!]?", text, re.I):
            obligation(a,b,"knowledge_cutoff")
            analysis_only.append((a,b))
    # A decision horizon is not a request for future observations, nor a
    # backwards-looking event window.  Its literal duration stays an obligation.
    for m in re.finditer(r"\b(?:в|на)\s+(?:следующ\w*|ближайш\w*)\s+(?:\d+|один|одного|два|двух|три|трех|четыре|шесть|двенадцать)\s+(?:дн\w*|месяц\w*|год\w*|лет)|\bна\s+горизонт\w*\s+(?:(?:\d+|одного|двух|трех)\s+)?(?:месяц\w*|год\w*|лет)|\b(?:over|in|for)\s+the\s+next\s+\d+\s+(?:days?|months?|years?)", qfold, re.I):
        if not _overlap(m.span(),analysis_only):
            obligation(*m.span(),fallback="commercial_assumptions")
            analysis_only.append(m.span())
    analytic = bool(re.search(r"\b(?:оцени\w*|оценит\w*|подготов\w*|собер\w*|пересмотр\w*|assess|evaluate|review|prepare)\b",q,re.I))
    if analytic:
        frames = (
            r"(?:оцен\w*|пересмотр\w*)\s+(?:программ\w*|стратеги\w*|интерес|основани\w*|возможност\w*|клиническ\w*\s+доказательств\w*|безопасност\w*)(?:\s+(?:продолж\w*|дальнейш\w*|развити\w*|разработк\w*|применени\w*|и|коммерческ\w*|обязательств\w*))*",
            r"(?:подготов\w*|собер\w*)\s+(?:независим\w*\s+)?(?:научн\w*\s+(?:и\s+инвестиционн\w*\s+)?)?досье",
            r"как\s+(?:один\s+из\s+фактор\w*\s+инвестиционн\w*\s+привлекательност\w*|направлени\w*\s+(?:дальнейш\w*\s+)?коммерческ\w*\s+инвестиц\w*)",
            r"\bк\s+лицензирован\w*",
            r"\bдля\s+(?:дальнейш\w*\s+)?(?:развити\w*|разработк\w*|продолжени\w*)",
        )
        for pattern in frames:
            for m in re.finditer(pattern,q,re.I):
                if not _overlap(m.span(),analysis_only):obligation(*m.span())
        for name in ORGANIZATIONS:
            for m in re.finditer(r"(?<!\w)"+re.escape(name)+r"(?!\w)",q,re.I):
                if not _overlap(m.span(),analysis_only):obligation(*m.span(),fallback="commercial_assumptions")
    # Explicit commercial/evidence-context clauses are output requests.  The
    # bounded introducers avoid turning arbitrary residual words into boilerplate.
    for pattern,kind in (
        (r"\bдля\s+(?:решени\w*\s+об\s+|дальнейш\w*\s+)?(?:инвестирован\w*|увеличени\w*\s+коммерческ\w*\s+обязательств\w*)[^.!?;]*", "commercial_assumptions"),
        (r";\s*(?:решени\w*\s+по\s+существующ\w*|возможност\w*\s+возобновлен\w*|коммерциализаци\w*|перспектив\w*\s+лицензирован\w*)[^.!?]*?(?=\s+до\s+"+DATE+r"|[.!?]|$)", "commercial_assumptions"),
        (r"\bс\s+учетом\s+[^.!?;]+", "primary_sources"),
        (r":\s*(?:достаточно\s+ли|какие\s+данные|what\s+evidence)[^.!?]+", "requested_analysis"),
    ):
        for m in re.finditer(pattern,qfold,re.I):
            if not _overlap(m.span(),analysis_only):analysis_fragment(*m.span(),fallback=kind)
    # Retain short requested outcome phrases from a selector sentence.
    for pattern, kind in (
        (r"(?:повышен\w*|снижен\w*|изменен\w*)\s+(?:HDL|LDL|HbA1c|массы\s+тела)", "endpoints"),
        (r"возможност\w*\s+нов\w*\s+показан\w*", "indication_expansion"),
        (r"инвестиционно[- ]научн\w*\s+досье", "commercial_assumptions"),
        (r"(?:ранн\w*\s+)?клиническ\w*\s+данн\w*", "primary_sources"),
        (r"контрол[ья]\s+массы\s+тела", "endpoints"),
    ):
        for m in re.finditer(pattern,q,re.I):
            if not _overlap(m.span(), analysis_only):
                obligation(*m.span(),fallback=kind)
    source_match = re.search(r"\b(?:в|из)\s+(?:датированн\w*\s+)?корпус\w*|\b(?:in|from)\s+(?:the\s+)?(?:provided\s+|dated\s+)?corpus\b",q,re.I)
    source_scope = {"kind": "provided_corpus" if source_match else "public", "available": not bool(source_match)}
    if source_match:
        errors.append({"text":source_match.group(),"reason":"explicit_source_corpus_required","source":source(q,*source_match.span())})
        spans.append(source_match.span())
    if intent == "identity_review":
        obligation(0,len(q),"identity")
        # Subject names remain selectors even though the entire question is an obligation.
    selector = list(q)
    for a,b in [*analysis_only,*cutoff_spans]:
        selector[a:b] = " "*(b-a)
    selector = "".join(selector)
    qualifiers = []
    for kind,value,pattern in QUALIFIERS:
        for m in re.finditer(r"(?<!\w)(?:"+pattern+r")(?!\w)",selector.replace("ё","е"),re.I):
            prefix = selector[max(0,m.start()-30):m.start()]
            polarity = "exclude" if re.search(r"\b(?:не|без|кроме|исключ\w*|no|not|without|excluding|except)\s*$",prefix,re.I) else "include"
            a,b=m.span()
            intro=re.search(r"\b(?:только|only)\s*$",selector[:a],re.I)
            tail=re.match(r"\s+(?:(?:клиническ\w*|clinical)\s+)?(?:исследован\w*|испытан\w*|studies|trials)\b",selector[b:],re.I)
            if intro:a=intro.start()
            if tail:b+=tail.end()
            qualifiers.append({"kind":kind,"value":value,"polarity":polarity,"source":source(q,a,b),"source_question":q})
            spans.append((a,b))
    cell = list(dict.fromkeys(v["value"] for v in qualifiers if v["kind"]=="cell_origin" and v["polarity"]=="include"))
    if len(cell)>1:
        errors.append({"text":q,"reason":"multiple_cell_origins_require_explicit_comparison","source":source(q,0,len(q))})
    regulatory_action = "any"
    initial = re.search(r"(?:первоначальн\w*|перв\w*|initial|first)\s+(?:(?:FDA|EMA|PMDA|NMPA)\s+)?(?:одобрен\w*|approvals?)",selector,re.I)
    if initial:
        regulatory_action = "initial_approval";spans.append(initial.span())
    later_indications=re.search(r"Не\s+включ\w*\s+нов\w*\s+показан\w*\s+последующ\w*\s+лет",q,re.I)
    if later_indications and initial:
        spans.append(later_indications.span())
    compound = []
    for m in re.finditer(r"(?:генотерап\w*|генн\w*\s+терап\w*|gene\s+therap\w*)\s+(?:друг\w*\s+тип\w*|of\s+other\s+types?)",selector,re.I):
        modalities = list(dict.fromkeys(e["canonical"] for e in entities if e["kind"]=="modality" and e["polarity"]=="include" and e["canonical"] in ("car_t","car_nk","til")))
        if modalities:
            compound.append({"kind":"modality_except","value":"gene","except_values":modalities,"source":source(q,*m.span()),"source_question":q})
            spans.append(m.span())
    # Known grammar attached to a recognized acronym is not a new biomedical term.
    for m in re.finditer(r"\b(?:у|среди)\s+пациент(?:ов|ами|ам|ах|ы)\b(?:\s+с\b)?|\b(?:in|among|for)\s+patients?\b(?:\s+with\b)?",q,re.I):
        spans.append(m.span())
    for e in entities:
        end = e["source"]["end"]
        m = re.match(r"[-‐‑–—](?:направленн\w*|таргетн\w*|targeted|терап\w*|therapy|клет\w*)",q[end:],re.I)
        if m:
            spans.append((e["source"]["start"],end+m.end()))
    roles = []
    for e in entities:
        if e["kind"]!="product" or e["polarity"]!="include":
            continue
        a,b = e["source"]["start"],e["source"]["end"]
        sentence_start = max([v for v in (q.rfind(".",0,a),q.rfind(";",0,a),q.rfind("!",0,a))])+1
        prefix = q[sentence_start:a]
        role = "primary"
        if intent=="identity_review":
            role="identity_subject"
        elif re.search(r"предшеств\w*|после\s+(?:(?:лечени\w*|терапи\w*)\s+)?|previous\s+|prior\s+|after\s+(?:(?:treatment|therapy)\s+with\s+)?",prefix[-70:],re.I):
            role="prior_therapy"
        elif _overlap((a,b),analysis_only):
            role="comparator" if re.search(r"сопостав\w*|сравн\w*|compare|versus",prefix,re.I) else "context"
        elif re.search(r"\b(?:плюс|plus|(?:в\s+)?комбинаци\w*\s+с)\b",prefix,re.I):
            role="regimen_component"
            cue=re.search(r"\b(?:плюс|plus|(?:в\s+)?комбинаци\w*\s+с)\s*$",prefix,re.I)
            if cue:spans.append((sentence_start+cue.start(),a))
        elif re.search(r"\b(?:против|versus|vs\.?)\s*$",prefix,re.I):
            role="comparator"
        if role!="context":
            roles.append({"canonical":e["canonical"],"role":role,"source":deepcopy(e["source"]),"source_question":q})
    if not any(r["role"] in ("primary","identity_subject") for r in roles) and roles and intent=="comparison":
        for row in roles:row["role"]="primary"
    # Repeated output requests can be recognized both by their sentence and by
    # a narrower grammar. Preserve distinct scopes, without charging twice.
    unique={}
    for item in obligations:
        key=(item["kind"],item["source"]["start"],item["source"]["end"])
        unique.setdefault(key,item)
    obligations=list(unique.values())
    if len(obligations)>100:
        obligations=[dict(id="o1",kind="requested_analysis",text=q,source=source(q,0,len(q)),source_question=q)]
        errors.append(dict(text=q,reason="too_many_independent_output_obligations",source=source(q,0,len(q))))
    for i,item in enumerate(obligations,1):item["id"]="o"+str(i)
    analysis = {"intent":intent,"obligations":obligations,"asset_roles":roles,"source_scope":source_scope}
    return {"selector_text":selector,"analysis":analysis,"analysis_only_spans":analysis_only,
            "covered_spans":spans+cutoff_spans,"clinical_qualifiers":qualifiers,
            "regulatory_action":regulatory_action,"cell_origin":cell[0] if len(cell)==1 else "",
            "compound_exclusions":compound,"cutoff":cutoff,"cutoff_spans":cutoff_spans,"unresolved":errors}


def named_trials(question):
    """Explicitly requested trial acronyms; never infer an NCT from spelling."""
    acronym=r'[A-Z]{3,}(?:[-‐‑–][A-Za-z0-9]+)*'
    patterns=(r'(?i:\bв\s+(?:исследовании|испытании)\s+)('+acronym+r')(?=[\s?.!,;:]|$)',
              r'(?i:\b(?:найди(?:те)?|find|locate)\s+(?:(?:исследование|испытание|the trial|trial)\s+)?)('+acronym+r')(?=\s*[,;:])',
              r'^\s*('+acronym+r')\s+(?:и|and)\s+('+acronym+r')\s*:',
              r'(?:^|\s)(?:В|в|In|in)\s+('+acronym+r')\s+(?:у\b|median\b)')
    result=[]
    for pattern in patterns:
        for m in re.finditer(pattern,question):
            for i in range(1,len(m.groups())+1):
                if m[i] not in {'FDA','EMA','NCT','NPV','CMC','CAR-T','HIV'}:
                    result.append(source(question,*m.span(i)))
    return result


def trial_product_mentions(q):
    """Literal product spellings explicitly attached to a named study by the user."""
    phrase=r'(?P<name>[A-Za-z][A-Za-z-]*(?: [a-z][a-z-]*)?(?:/[A-Za-z][A-Za-z-]*(?: [a-z][a-z-]*)?)?)'
    pattern=r'(?:^|\s)(?:В|в|In|in)\s+(?P<trial>[A-Z]{3,}(?:[-‐‑–][A-Za-z0-9]+)*)\s+(?:у|with)\s+'+phrase+r'(?=\s+(?:медиан\w*|median|[—–]))'
    for m in re.finditer(pattern,q):
        for n in re.finditer(r'[^/]+',m['name']):
            a=m.start('name')+n.start();b=m.start('name')+n.end()
            yield m['trial'],source(q,a,b)


def literal_products(q, existing):
    """Literal query selectors, never synonym, ontology or identity assertions."""
    occupied=[(e["source"]["start"],e["source"]["end"]) for e in existing]
    patterns = (
        r"\b[a-z]{3,}(?:mab|nib|parib|cept|tide|ciclib|platin|citabine|rapib|leucel)(?:\s+(?:deruxtecan|emtansine|vedotin|govitecan|ozogamicin|tesirine|mafodotin))?\b",
        r"(?<!\w)[A-Z]{1,5}-[A-Z]{0,2}\d{2,6}[A-Za-z]?(?!\w)",
        r"(?<!\w)[A-Z][a-z]{2,12}-[A-Z](?!\w)",
    )
    out=[]
    for pattern in patterns:
        for m in re.finditer(pattern,q):
            if _overlap(m.span(),occupied) or m.group().casefold() in {"peptide","polypeptide","nucleotide","oligonucleotide"}:continue
            occupied.append(m.span())
            out.append({"kind":"product","canonical":m.group(),"term":m.group(),"ids":[],
                        "source":source(q,*m.span()),"polarity":"include","mapping_basis":"literal_named_asset_not_identity"})
    for name in dict.fromkeys(v['text'] for _,v in trial_product_mentions(q)):
        for repeated in re.finditer(r'(?<!\w)'+re.escape(name)+r'(?!\w)',q,re.I):
            if not _overlap(repeated.span(),occupied):
                out.append(dict(kind='product',canonical=name,term=repeated.group(),ids=[],
                                source=source(q,*repeated.span()),polarity='include',
                                mapping_basis='literal_named_asset_not_identity'))
                occupied.append(repeated.span())
    if re.search(r'одобрен\w*|регуляторн\w*|(?:FDA|EMA|CHMP)\b',q,re.I):
        for m in re.finditer(r'(?:^\s*|(?i:\bбыл[аи]?\s+ли\s+))([A-Z][a-z]{3,})(?=\s*[:(])',q):
            if not _overlap(m.span(1),occupied):
                name=m[1]
                out.append(dict(kind='product',canonical=name,term=name,ids=[],source=source(q,*m.span(1)),
                                polarity='include',mapping_basis='literal_named_asset_not_identity'))
                occupied.append(m.span(1))
    return out


def role_products(composition, entities):
    roles=composition["analysis"]["asset_roles"]
    primary=list(dict.fromkeys(r["canonical"] for r in roles if r["role"] in ("primary","identity_subject")))
    if composition["analysis"]["intent"]=="comparison":
        primary=list(dict.fromkeys(r["canonical"] for r in roles if r["role"] in ("primary","comparator","identity_subject")))
    logic="any" if composition["analysis"]["intent"] in ("comparison","identity_review") else "all"
    if len(primary)>1:
        positions=sorted([r for r in roles if r["canonical"] in primary],key=lambda v:v["source"]["start"])
        q=positions[0]["source_question"]
        if all(re.fullmatch(r"\s+(?:or|или|либо)\s+",q[a["source"]["end"]:b["source"]["start"]],re.I) for a,b in zip(positions,positions[1:])):
            # Existing query and source adapters implement one bounded product union.
            logic="any"
        if all(re.fullmatch(r"\s*/\s*",q[a["source"]["end"]:b["source"]["start"]]) for a,b in zip(positions,positions[1:])):
            logic="any"
            composition["analysis"]["obligations"].append({"id":"o"+str(len(composition["analysis"]["obligations"])+1),
                "kind":"identity","text":q[positions[0]["source"]["start"]:positions[-1]["source"]["end"]],
                "source":source(q,positions[0]["source"]["start"],positions[-1]["source"]["end"]),"source_question":q})
    return primary,logic



def operator_scope_issues(q, constraints, composition, retrieval):
    """Admit only operators represented identically by search and source predicates.

    This is deliberately not a free-form Boolean parser. Flat alternatives in
    existing union fields are supported; unrepresented structure fails closed.
    Source spans, rather than punctuation removal or model guesses, define operands.
    """
    selector=composition['selector_text']
    rows=[c for c in constraints if c['kind'] in {
        'disease','product','mechanism','pharmacological_class','target','modality',
        'trial','country','phase','population_or_design','hard_filter','period','compound_exclusion'}]
    issues=[]; choices=set()
    def issue(match, reason):
        issues.append(dict(text=q[match.start():match.end()],reason=reason,
                           source=source(q,match.start(),match.end())))
    def containing(match):
        return [c for c in rows if c['source']['start']<=match.start() and c['source']['end']>=match.end()]
    def sides(match):
        left=[c for c in rows if c['source']['end']<=match.start()]
        right=[c for c in rows if c['source']['start']>=match.end()]
        if not left or not right:return [],[]
        end=max(c['source']['end'] for c in left);start=min(c['source']['start'] for c in right)
        return [c for c in left if c['source']['end']==end],[c for c in right if c['source']['start']==start]
    disjunctions=[]
    for match in re.finditer(r'\b(?:or|или|либо)\b',selector,re.I):
        owners=containing(match)
        if owners:
            # A named concept may contain a connective. A phase list already has
            # an explicit membership operator in its single source-bound atom.
            if all(c['kind']=='phase' and c.get('match')=='any' for c in owners):continue
            if all(c['kind'] in ('disease','product','mechanism','pharmacological_class','target','modality') for c in owners):continue
            # A bounded severity band is one typed cohort predicate, with its
            # literal source-bound connective, not a flattened arbitrary OR.
            if all(c['kind']=='population_or_design' and c['value'] in
                   ('population:mild_to_moderate','population:moderate_to_severe')
                   and c['enforcement']=='post_filter' for c in owners):continue
            issue(match,'boolean_disjunction_not_represented');continue
        disjunctions.append(match)
        left,right=sides(match)
        kinds={c['kind'] for c in left}&{c['kind'] for c in right}
        allowed=kinds & {'country','product','modality'}
        if left and right and all(c['polarity']=='exclude' for c in left+right):
            clause_start=max(selector.rfind(mark,0,match.start()) for mark in '.;!?')+1
            head=selector[clause_start:min(c['source']['start'] for c in left)]
            if re.search(r'\b(?:without|excluding|except|без|кроме|исключ\w*|не\s+включ\w*)\b',head,re.I):
                # Explicit 'exclude A or B' is NOT A AND NOT B; current typed
                # exclusions already implement this finite negative list.
                continue
        if not left or not right or any(c['polarity']!='include' for c in left+right):
            issue(match,'boolean_disjunction_or_negation_scope_unsupported');continue
        if len(allowed)!=1 or len(kinds)!=1:
            issue(match,'boolean_disjunction_requires_separate_typed_plan');continue
        kind=next(iter(allowed))
        if kind=='product' and retrieval.get('product_logic')!='any':
            issue(match,'boolean_product_disjunction_not_flat');continue
        choices.add(kind)
    connective_spans=[]
    for match in re.finditer(r'\b(?:and|и)\b',selector,re.I):
        if containing(match):continue
        left,right=sides(match)
        if not left or not right:continue
        connective_spans.append(match)
        if all(c['kind']=='modality' and c['polarity']=='include' for c in left+right):
            a={c['value'] for c in left};b={c['value'] for c in right}
            # More-specific modalities imply their generic parent; unrelated
            # modalities require conjunction support instead of an ANY predicate.
            hierarchy={'car_t':{'cell','gene'},'car_nk':{'cell','gene'},'til':{'cell'},
                       'adc':{'antibody','molecule'},'bispecific_antibody':{'antibody','molecule'}}
            compatible=all(x==y or y in hierarchy.get(x,set()) or x in hierarchy.get(y,set()) for x in a for y in b)
            if not compatible:issue(match,'boolean_modality_conjunction_requires_typed_plan')
    if disjunctions and connective_spans:
        for match in connective_spans:issue(match,'boolean_mixed_connectives_require_explicit_plan')
    if disjunctions:
        for match in re.finditer(r'[()]',selector):
            if not containing(match):issue(match,'boolean_grouping_requires_explicit_plan')
    for match in re.finditer(r'\b(?:neither|nor|unless|либо\s+не)\b',selector,re.I):
        if not containing(match):issue(match,'boolean_negation_scope_requires_explicit_plan')
    return issues,choices



def disambiguate_abbreviations(q, entities):
    """An editorial abbreviation needs an explicit expansion in this query.

    РПЖ is not a pinned MeSH term. Both represented Russian full disease names
    share these initials; demographic or embedding similarity is not resolution.
    """
    kept=[];issues=[];covered=[]
    possibilities={'Prostate Cancer','Pancreatic Cancer'}
    explicit=[e for e in entities if e['kind']=='disease' and e['canonical'] in possibilities and e['term'].casefold()!='рпж']
    labels={e['canonical'] for e in explicit}
    for entity in entities:
        if entity['kind']!='disease' or entity['term'].casefold()!='рпж':
            kept.append(entity);continue
        covered.append((entity['source']['start'],entity['source']['end']))
        if len(labels)==1:
            expansion=explicit[0]
            item=deepcopy(entity)
            item.update(canonical=expansion['canonical'],ids=deepcopy(expansion['ids']),concept_id=expansion['concept_id'],
                        mapping_basis='explicit_query_expansion_not_ontology_alias')
            kept.append(item)
        else:
            issues.append(dict(text=entity['source']['text'],reason='ambiguous_abbreviation_requires_full_disease_name',source=deepcopy(entity['source'])))
    return kept,issues,covered
