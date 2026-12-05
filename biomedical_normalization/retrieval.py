"""Deterministic candidate retrieval. No function in this module accepts identity.

Scores are ranking signals, never probabilities. Import and lexical/graph use
are dependency-free and do not access the network. Optional transformer models
must already exist in a local directory and are loaded without remote code.
"""
from __future__ import annotations

from collections import Counter
from copy import deepcopy
import hashlib
import importlib.util
import math
from pathlib import Path
import re
import unicodedata
from typing import Iterable, Mapping, Any

VERSION = "biomedical-retrieval/1.0"
CANDIDATE_REASONS = ("candidate_only", "score_is_not_identity_confidence")
_DASHES = str.maketrans({c: "-" for c in "\u2010\u2011\u2012\u2013\u2014\u2212"})
_FAMILIES = {
    "sapbert": ("cls", ""),
    "multilingual_sapbert": ("cls", ""),
    "biomedbert": ("mean", ""),
    "biolinkbert": ("mean", ""),
    "multilingual_e5": ("mean", "e5"),
    "bge_m3": ("cls", ""),
}


def _limit(value: int) -> int:
    if isinstance(value, bool) or not isinstance(value, int) or value < 0:
        raise ValueError("limit must be a nonnegative integer")
    return value


def retrieval_key(text: str) -> str:
    """Search normalization only: do not use this as an identity key."""
    if not isinstance(text, str):
        raise TypeError("text must be a string")
    return " ".join(unicodedata.normalize("NFKC", text).translate(_DASHES).casefold().split())


def _ngrams(text: str) -> Counter:
    # Preserve +, /, digits and hyphens; nearby codes still remain candidates.
    padded = " " + retrieval_key(text) + " "
    return Counter(padded[i:i + n] for n in (2, 3, 4)
                   for i in range(max(0, len(padded) - n + 1)))


def _tokens(text: str) -> Counter:
    return Counter(re.findall(r"\w+|[+/\-]", retrieval_key(text), re.UNICODE))


def _names(entities: Iterable[Mapping[str, Any]]) -> list[dict]:
    rows, seen = [], set()
    for entity in entities:
        entity_id = entity.get("id")
        if not isinstance(entity_id, str) or not entity_id:
            raise ValueError("every candidate entity requires a nonempty string id")
        if entity_id in seen:
            raise ValueError("duplicate candidate entity id: " + entity_id)
        seen.add(entity_id)
        entity_refs = entity.get("source_ids", [])
        values = [(entity.get("label", ""), "preferred_label", entity_refs)]
        for alias in entity.get("aliases", []):
            if isinstance(alias, str):
                values.append((alias, "alias:unverified", []))
            elif isinstance(alias, Mapping):
                values.append((alias.get("text", ""), "alias:" + str(alias.get("relation", "unverified")),
                               alias.get("source_ids", entity_refs)))
        emitted = {}
        for name, origin, references in values:
            if not isinstance(name, str) or not name.strip():
                continue
            refs = sorted({ref for ref in references if isinstance(ref, str)}) if isinstance(references, (list, tuple)) else []
            key = retrieval_key(name)
            if key in emitted:
                emitted[key]["name_source_ids"] = sorted(set(emitted[key]["name_source_ids"] + refs))
                continue
            row = {"entity_id": entity_id, "text": name, "origin": origin, "name_source_ids": refs}
            emitted[key] = row
            rows.append(row)
    return rows


def _reduce_ranked(rows: list[dict], scores: list[float], limit: int, method: str,
                   *, positive_only: bool = True) -> list[dict]:
    best = {}
    for row, score in zip(rows, scores):
        if not math.isfinite(score) or (positive_only and score <= 0):
            continue
        entity_id = row["entity_id"]
        candidate = {
            "entity_id": entity_id,
            "score": round(float(score), 12),
            "method": method,
            "reasons": list(CANDIDATE_REASONS) + ["matched:" + row["origin"]],
            "matched_text": row["text"],
            "name_source_ids": list(row.get("name_source_ids", [])),
        }
        old = best.get(entity_id)
        if old is None or candidate["score"] > old["score"]:
            best[entity_id] = candidate
    return sorted(best.values(), key=lambda c: (-c["score"], c["entity_id"]))[:limit]


class LexicalIndex:
    """Alias-level TF-IDF character retrieval and BM25; max score per entity."""

    def __init__(self, entities: Iterable[Mapping[str, Any]]):
        self.rows = _names(entities)
        grams = [_ngrams(row["text"]) for row in self.rows]
        document_frequency = Counter(g for counts in grams for g in counts)
        n = len(grams)
        self.idf = {g: math.log((n + 1) / (df + 1)) + 1 for g, df in document_frequency.items()}
        self.vectors = [self._vector(counts) for counts in grams]
        self.token_counts = [_tokens(row["text"]) for row in self.rows]
        term_df = Counter(t for counts in self.token_counts for t in counts)
        self.bm25_idf = {t: math.log(1 + (n - df + 0.5) / (df + 0.5)) for t, df in term_df.items()}
        self.lengths = [sum(counts.values()) for counts in self.token_counts]
        self.average_length = sum(self.lengths) / max(1, n)
        self.manifest = {
            "version": VERSION,
            "names": len(self.rows),
            "entities": len({row["entity_id"] for row in self.rows}),
            "character_ngram_range": [2, 4],
            "aggregation": "max_alias_score_per_entity",
            "identity_decision": False,
        }

    def _vector(self, counts: Counter) -> dict[str, float]:
        # Unknown query grams remain in the denominator to penalize mismatches.
        weights = {g: (1 + math.log(tf)) * self.idf.get(g, 1.0) for g, tf in counts.items()}
        norm = math.sqrt(sum(w * w for w in weights.values()))
        return {g: w / norm for g, w in weights.items()} if norm else {}

    def propose(self, text: str, limit: int = 10) -> list[dict]:
        limit = _limit(limit)
        if not retrieval_key(text) or not limit or not self.rows:
            return []
        query = self._vector(_ngrams(text))
        scores = [min(1.0, sum(value * vector.get(g, 0.0) for g, value in query.items()))
                  for vector in self.vectors]
        return _reduce_ranked(self.rows, scores, limit, "char_ngram_tfidf_v1")

    def propose_bm25(self, text: str, limit: int = 10) -> list[dict]:
        limit = _limit(limit)
        terms = _tokens(text)
        if not retrieval_key(text) or not limit or not self.rows:
            return []
        scores = []
        for counts, length in zip(self.token_counts, self.lengths):
            score = 0.0
            for term in terms:
                tf = counts.get(term, 0)
                if tf:
                    denominator = tf + 1.2 * (1 - 0.75 + 0.75 * length / (self.average_length or 1))
                    score += self.bm25_idf.get(term, 0.0) * tf * 2.2 / denominator
            scores.append(score)
        return _reduce_ranked(self.rows, scores, limit, "bm25_v1")


def propose(text: str, entities: Iterable[Mapping[str, Any]], limit: int = 10) -> list[dict]:
    """Compatibility entry point; cache LexicalIndex for repeated queries."""
    return LexicalIndex(entities).propose(text, limit)


def propose_graph(seed_entity_ids: Iterable[str], entities: Iterable[Mapping[str, Any]],
                  relations: Iterable[Mapping[str, Any]], limit: int = 10) -> list[dict]:
    """Return one-hop neighbors without making equivalence/transitivity claims.

    Direction and predicate are retained. The value 1.0 is a one-hop ranking
    indicator, not confidence. The seed itself is not emitted.
    """
    limit = _limit(limit)
    valid = {entity["id"] for entity in entities}
    seeds = set(seed_entity_ids) & valid
    results = {}
    for relation in relations:
        subject, obj, predicate = (relation.get(k) for k in ("subject", "object", "predicate"))
        if subject not in valid or obj not in valid or not isinstance(predicate, str) or not predicate:
            continue
        for seed, neighbor, direction in ((subject, obj, "forward"), (obj, subject, "reverse")):
            if seed not in seeds or neighbor in seeds:
                continue
            reasons = list(CANDIDATE_REASONS) + [
                "graph_seed:" + seed, "graph_relation:" + predicate, "graph_direction:" + direction,
                "no_transitive_closure",
            ]
            if neighbor in results:
                results[neighbor]["reasons"] = sorted(set(results[neighbor]["reasons"] + reasons))
                results[neighbor]["supporting_relations"].append(deepcopy(dict(relation)))
            else:
                results[neighbor] = {
                    "entity_id": neighbor, "score": 1.0, "method": "graph_one_hop_v1", "reasons": reasons,
                    "supporting_relations": [deepcopy(dict(relation))],
                }
    return [results[key] for key in sorted(results)[:limit]]


def embedding_availability(model_dir: str | Path | None = None) -> dict:
    dependencies = {name: importlib.util.find_spec(name) is not None
                    for name in ("torch", "transformers", "safetensors")}
    result = {"dependencies": dependencies, "network_used": False, "status": "not_run"}
    if model_dir is None:
        result["reason"] = "no_local_model_directory_configured"
    elif not Path(model_dir).is_dir():
        result["reason"] = "local_model_directory_missing"
    elif not all(dependencies.values()):
        result["reason"] = "dependency_unavailable"
    else:
        result["status"] = "available_not_run"
        result["reason"] = "local_directory_and_dependencies_present_not_model_validation"
    return result


class LocalEmbeddingIndex:
    """Optional CPU dense proposals from an existing, licensed local snapshot.

    Supported families fix pooling and prefixes. No download function, provider,
    API key, automatic model discovery, GPU use, remote code or pickle fallback.
    Explicit runtime dependencies: torch, transformers and safetensors.
    """

    def __init__(self, model_dir: str | Path, entities: Iterable[Mapping[str, Any]],
                 family: str = "sapbert", max_length: int = 128, batch_size: int = 4,
                 threads: int = 2):
        path = Path(model_dir)
        if not path.is_dir():
            raise ValueError("model_dir must be an existing local directory; downloads are disabled")
        if family not in _FAMILIES:
            raise ValueError("unsupported embedding family")
        if not (isinstance(max_length, int) and not isinstance(max_length, bool) and max_length >= 8):
            raise ValueError("max_length must be an integer >= 8")
        if not (isinstance(batch_size, int) and not isinstance(batch_size, bool) and batch_size > 0):
            raise ValueError("batch_size must be positive")
        if not (isinstance(threads, int) and not isinstance(threads, bool) and threads > 0):
            raise ValueError("threads must be positive")
        available = embedding_availability(path)
        if available["status"] != "available_not_run":
            raise RuntimeError("local embedding dependency unavailable: " + str(available["dependencies"]))
        # Imports are deferred so mandatory normalization remains stdlib-only.
        import torch
        from transformers import AutoModel, AutoTokenizer
        self.torch = torch
        torch.set_num_threads(threads)
        self.family, (self.pooling, self.prefix_family) = family, _FAMILIES[family]
        self.max_length, self.batch_size = max_length, batch_size
        self.tokenizer = AutoTokenizer.from_pretrained(
            str(path.resolve()), local_files_only=True, trust_remote_code=False)
        self.model = AutoModel.from_pretrained(
            str(path.resolve()), local_files_only=True, trust_remote_code=False, use_safetensors=True)
        self.model.to(device="cpu", dtype=torch.float32)
        self.model.eval()
        self.rows = _names(entities)
        self.vectors = self._encode([row["text"] for row in self.rows], query=False)
        files = {}
        for file in sorted(path.rglob("*")):
            if file.is_file() and (file.suffix in {".json", ".safetensors", ".txt", ".model"}
                                   or file.name.startswith("LICENSE")):
                digest = hashlib.sha256()
                with file.open("rb") as stream:
                    for chunk in iter(lambda: stream.read(1024 * 1024), b""):
                        digest.update(chunk)
                files[str(file.relative_to(path))] = digest.hexdigest()
        self.manifest = {
            "version": VERSION, "family": family, "pooling": self.pooling,
            "max_length": max_length, "batch_size": batch_size, "threads": threads,
            "device": "cpu", "dtype": "float32", "network_used": False, "local_files_only": True,
            "trust_remote_code": False, "file_sha256": files,
            "identity_decision": False, "names": len(self.rows),
        }

    def _encode(self, texts: list[str], query: bool):
        torch = self.torch
        outputs = []
        for start in range(0, len(texts), self.batch_size):
            batch = texts[start:start + self.batch_size]
            if self.prefix_family == "e5":
                batch = [("query: " if query else "passage: ") + text for text in batch]
            # Silent truncation can discard code suffixes or combination members.
            probe = self.tokenizer(batch, truncation=False, add_special_tokens=True)
            if any(len(ids) > self.max_length for ids in probe["input_ids"]):
                raise ValueError("embedding input exceeds max_length; no silent truncation permitted")
            tokens = self.tokenizer(batch, padding=True, truncation=False, return_tensors="pt")
            with torch.inference_mode():
                hidden = self.model(**tokens).last_hidden_state
                if self.pooling == "cls":
                    vectors = hidden[:, 0]
                else:
                    mask = tokens["attention_mask"].unsqueeze(-1).to(hidden.dtype)
                    vectors = (hidden * mask).sum(1) / mask.sum(1).clamp(min=1)
                vectors = torch.nn.functional.normalize(vectors.float(), p=2, dim=1)
            outputs.append(vectors.cpu())
        return torch.cat(outputs, dim=0) if outputs else torch.empty((0, 0))

    def propose_modes(self, text: str, limit: int = 10) -> dict[str, list[dict]]:
        """Compare all names and preferred labels using one encoded query.

        Both modes reuse exactly the same document vectors. This ablation
        removes aliases from candidate retrieval, without altering the gold
        corpus or claiming that pretrained models have never seen those names.
        """
        limit = _limit(limit)
        if not retrieval_key(text) or not limit or not self.rows:
            return {"all_names": [], "preferred_labels": []}
        query = self._encode([text], query=True)
        scores = (self.vectors @ query[0]).tolist()
        preferred = [(row, score) for row, score in zip(self.rows, scores)
                     if row["origin"] == "preferred_label"]
        modes = {
            "all_names": (self.rows, scores),
            "preferred_labels": ([row for row, _ in preferred], [score for _, score in preferred]),
        }
        results = {}
        for mode, (rows, mode_scores) in modes.items():
            candidates = _reduce_ranked(rows, mode_scores, limit, "local_dense_" + self.family,
                                        positive_only=False)
            for candidate in candidates:
                candidate["reasons"] += ["no_automatic_identity_acceptance", "local_model_snapshot",
                                         "index_mode:" + mode]
                if self.family in {"biomedbert", "biolinkbert"}:
                    candidate["reasons"].append("mlm_backbone_not_synonym_linker")
            results[mode] = candidates
        return results

    def propose(self, text: str, limit: int = 10) -> list[dict]:
        return self.propose_modes(text, limit)["all_names"]
