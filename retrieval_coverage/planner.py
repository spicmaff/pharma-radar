"""Auditable lexical/concept expansion, never automatic entity equivalence."""
from dataclasses import replace
import re
import unicodedata
from .models import Query, digest
from .identity import extract_identifiers

# Search concepts, not identity or clinical effect claims. Users can supply aliases
# with documentary provenance through options.aliases/options.alias_sources.
CONCEPTS = {
    "parkinson": ["Parkinson disease", "Parkinson's disease", "болезнь Паркинсона", "パーキンソン病", "帕金森病"],
    "type 1 diabetes": ["type 1 diabetes", "type I diabetes", "T1D", "сахарный диабет 1 типа", "1型糖尿病", "1型糖尿病"],
    "lupus": ["systemic lupus erythematosus", "SLE", "системная красная волчанка", "全身性エリテマトーデス", "系统性红斑狼疮"],
    "thalassemia": ["beta thalassemia", "beta-thalassaemia", "β-thalassemia", "бета-талассемия", "βサラセミア", "β地中海贫血"],
    "car t": ["CAR-T", "CAR T", "chimeric antigen receptor T", "химерный антигенный рецептор", "CAR-T细胞", "CAR-T細胞"],
    "pluripotent": ["induced pluripotent stem cell", "induced pluripotent stem cells", "iPSC", "iPS cell", "iPS cells", "iPS-cell-derived", "chemically induced pluripotent stem cell", "CiPSC", "индуцированные плюрипотентные", "人工多能性幹細胞", "诱导多能干细胞"],
}
ALIASES = {
    "olaparib": ["olaparib", "Lynparza", "AZD2281", "オラパリブ", "奥拉帕利", "олапариб"],
    "trastuzumab deruxtecan": ["trastuzumab deruxtecan", "DS-8201", "T-DXd", "Enhertu", "トラスツズマブ デルクステカン", "德曲妥珠单抗"],
}
ALIAS_SOURCES = {
    "olaparib": ["https://www.ema.europa.eu/en/medicines/human/EPAR/lynparza"],
    "trastuzumab deruxtecan": ["https://www.ema.europa.eu/en/medicines/human/EPAR/enhertu"],
}


def _matching_groups(query):
    folded = unicodedata.normalize("NFKC", query.text).casefold().replace("-", " ")
    groups = []
    covered = set()
    for key, values in {**CONCEPTS, **ALIASES}.items():
        spans = []
        for value in [key] + values:
            needle = unicodedata.normalize("NFKC", value).casefold().replace("-", " ")
            cjk = bool(re.search(r"[\u3040-\u30ff\u3400-\u9fff]", needle))
            pattern = re.escape(needle) if cjk else r"(?<!\w)" + re.escape(needle) + r"(?!\w)"
            spans.extend(m.span() for m in re.finditer(pattern, folded))
        if spans:
            groups.append((key, values))
            covered.update(i for lo, hi in spans for i in range(lo, hi))
    residual = "".join(" " if i in covered else c for i, c in enumerate(folded))
    residual = re.sub(r"\b(?:and|or)\b", " ", residual)
    residual = " ".join(residual.split()).strip("() ")
    return groups, residual


def expansion_terms(query):
    groups, _ = _matching_groups(query)
    expansions = []
    provenance = []
    for key, values in groups:
        expansions.extend(values)
        provenance.append(dict(concept=key, basis="curated_search_vocabulary",
                               identity_equivalence=False, sources=ALIAS_SOURCES.get(key, [])))
    aliases = query.options.get("aliases", [])
    if not isinstance(aliases, list) or not all(isinstance(s, str) and 0 < len(s) <= 200 for s in aliases):
        raise ValueError("aliases must be a list of non-empty short strings")
    expansions.extend(aliases)
    if aliases:
        provenance.append(dict(basis="user_supplied_search_aliases", sources=query.options.get("alias_sources", []),
                               identity_equivalence=False))
    return list(dict.fromkeys(expansions)), provenance


def plan(query, expand=True):
    stages = [dict(stage="primary", query=query.to_dict(), reason="Unmodified user query")]
    terms, provenance = expansion_terms(query)
    advanced = bool(re.search(r"[\[\]]|\b[A-Za-z_]+:|\b(?:AND|OR|NOT)\b", query.text))
    if expand and advanced:
        stages[0]["expansion_status"] = "native_syntax_preserved_no_automatic_rewrite"
    if expand and terms and not advanced:
        # OR within a concept, AND across concepts, and preserve unmatched context.
        groups, residual = _matching_groups(query)
        blocks = ["(" + " OR ".join('"' + t.replace('"', '') + '"' for t in values) + ")" for _, values in groups]
        if residual:
            blocks.append("(" + residual + ")")
        branches = ["(" + query.text + ")"]
        if blocks:
            branches.append("(" + " AND ".join(blocks) + ")")
        branches.extend('("' + t.replace('"', '') + '")' for t in query.options.get("aliases", []))
        expanded = replace(query, text=" OR ".join(branches))
        stages.append(dict(stage="synonyms", query=expanded.to_dict(), reason="OR within concepts; AND between concepts; original scope retained",
                           expansion_provenance=provenance))
    ids = list(query.identifiers)
    for values in extract_identifiers(query.text).values():
        ids.extend(values)
    for identifier in dict.fromkeys(ids):
        direct = replace(query, text="", identifiers=[identifier])
        stages.append(dict(stage="identifier", query=direct.to_dict(), reason="Exact public identifier lookup"))
    seen = set()
    result = []
    for item in stages:
        h = digest(item["query"])
        if h not in seen:
            seen.add(h)
            result.append(item)
    return result


def split_date_query(query):
    """Two disjoint date windows; caller retains parent counts as diagnostics only."""
    import datetime as dt
    if not query.since or not query.until or query.since == query.until:
        return []
    lo, hi = dt.date.fromisoformat(query.since), dt.date.fromisoformat(query.until)
    mid = lo + (hi - lo) // 2
    return [replace(query, until=mid.isoformat()),
            replace(query, since=(mid + dt.timedelta(days=1)).isoformat())]
