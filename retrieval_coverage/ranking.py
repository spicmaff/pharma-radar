"""Local BM25 + vocabulary/character retrieval with reciprocal rank fusion.

Optional externally computed LOCAL embeddings can add a semantic channel.
No embedding model, external inference service or clinical score is implied.
"""
from collections import Counter
import math
import re
import unicodedata
from .identity import normalize
from .planner import expansion_terms


def tokens(text):
    text = unicodedata.normalize("NFKC", text).casefold()
    words = re.findall(r"[^\W_]+", text, re.UNICODE)
    # CJK bigrams improve lexical matching without claiming translation/semantics.
    for run in re.findall(r"[\u3040-\u30ff\u3400-\u9fff]+", text):
        words.extend(run[i:i + 2] for i in range(len(run) - 1))
    return words


def bm25(query, documents, k1=1.2, b=0.75):
    corpus = [Counter(tokens(d)) for d in documents]
    terms = set(tokens(query))
    n = len(corpus)
    avg = sum(sum(c.values()) for c in corpus) / n if n else 1
    freq = Counter(t for c in corpus for t in c)
    scores = []
    for c in corpus:
        length = sum(c.values())
        score = 0.0
        for t in terms:
            f = c.get(t, 0)
            if f:
                idf = math.log(1 + (n - freq[t] + 0.5) / (freq[t] + 0.5))
                score += idf * f * (k1 + 1) / (f + k1 * (1 - b + b * length / (avg or 1)))
        scores.append(score)
    return scores


def char_similarity(query, document):
    def grams(text):
        text = " ".join(tokens(text))
        return {text[i:i + 3] for i in range(max(0, len(text) - 2))}
    q, d = grams(query), grams(document)
    return len(q & d) / math.sqrt(len(q) * len(d)) if q and d else 0.0


def cosine(a, b):
    if not a or len(a) != len(b):
        raise ValueError("Semantic vectors must have the same non-zero dimension")
    if any(not isinstance(x, (int, float)) or not math.isfinite(x) for x in a + b):
        raise ValueError("Semantic vectors must be finite numeric values")
    den = math.sqrt(sum(x * x for x in a) * sum(x * x for x in b))
    return sum(x * y for x, y in zip(a, b)) / den if den else 0.0


def rank(records, query, *, embeddings=None, query_vector=None, model_provenance=None):
    if not records:
        return []
    docs = [r.get("title", "") + " " + r.get("title", "") + " " + r.get("abstract", "") for r in records]
    terms, _ = expansion_terms(query)
    channels = {
        "bm25": bm25(query.text, docs),
        "vocabulary_bm25": bm25(" ".join([query.text] + terms), docs),
        "character_similarity": [char_similarity(query.text, r.get("title", "")) for r in records],
    }
    if embeddings is not None:
        if not query_vector or not model_provenance:
            raise ValueError("Local embedding vectors require query_vector and model provenance")
        channels["local_semantic"] = [
            cosine(query_vector, embeddings[r["retrieval_id"]]) if r["retrieval_id"] in embeddings else 0.0
            for r in records
        ]
    fused = [0.0] * len(records)
    positions = {}
    for channel, scores in channels.items():
        order = sorted(range(len(records)), key=lambda i: (-scores[i], records[i]["retrieval_id"]))
        positions[channel] = {}
        for pos, index in enumerate(order, 1):
            if scores[index] > 0:
                fused[index] += 1 / (60 + pos)
                positions[channel][index] = pos
    # Query identifiers can be DOI URLs or PMID-prefixed values; compare using
    # the same namespace normalization as document deduplication.
    namespaces = {ns.lower() for row in records for ns in row.get("identifiers", {})}
    wanted = {ns: {normalize(ns, value) for value in query.identifiers} for ns in namespaces}
    result = []
    for i, record in enumerate(records):
        exact = any(normalize(ns, v) in wanted.get(ns.lower(), set())
                    for ns, vals in record.get("identifiers", {}).items() for v in vals)
        result.append(dict(retrieval_id=record["retrieval_id"], rank=0, exact_identifier=exact,
                           rrf=round(fused[i], 9),
                           channels={name: dict(score=round(scores[i], 9), rank=positions[name].get(i)) for name, scores in channels.items()},
                           method="BM25/vocabulary/characters/RRF" + ("/local-embedding" if embeddings is not None else ""),
                           model_provenance=model_provenance if embeddings is not None else None,
                           interpretation="Screening order only; not relevance adjudication or evidence strength"))
    result.sort(key=lambda r: (not r["exact_identifier"], -r["rrf"], r["retrieval_id"]))
    for pos, row in enumerate(result, 1):
        row["rank"] = pos
    return result
