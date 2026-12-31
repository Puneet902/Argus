"""Hybrid vector + BM25/keyword rule store with RRF fusion and idempotent ingestion."""

from __future__ import annotations

import math
from collections import Counter
from collections.abc import Sequence
from typing import Any

from contracts.domain import SearchHit, SecurityRule
from contracts.errors import EmbeddingMismatchError
from contracts.interfaces import VectorStore
from knowledge.validator import validate_rules
from testkit.embeddings import cosine_similarity, deterministic_embed, tokenize


def rule_to_search_text(rule: SecurityRule) -> str:
    """Build searchable text representation for a rule."""
    tags = " ".join(rule.tags)
    langs = " ".join(rule.languages)
    cwe = rule.cwe_id or ""
    return (
        f"{rule.id} {rule.title} {rule.area.value} {langs} {cwe} {tags} "
        f"{rule.rule} {rule.bad_example} {rule.good_example}"
    )


class HybridRuleStore(VectorStore):
    """Offline-capable hybrid VectorStore using cosine similarity + BM25 + RRF."""

    def __init__(self, *, embedding_model: str = "argus-hash-v1", vector_dim: int = 128) -> None:
        self._embedding_model = embedding_model
        self._vector_dim = vector_dim
        self._docs: dict[str, tuple[str, list[float], dict[str, Any]]] = {}
        self._rules: dict[str, SecurityRule] = {}

    @property
    def embedding_model(self) -> str:
        return self._embedding_model

    @property
    def vector_dim(self) -> int:
        return self._vector_dim

    def upsert(
        self,
        doc_id: str,
        text: str,
        embedding: Sequence[float],
        metadata: dict[str, Any],
    ) -> None:
        if len(embedding) != self._vector_dim:
            raise EmbeddingMismatchError(
                f"Expected dim {self._vector_dim}, got {len(embedding)} for {doc_id}"
            )
        doc_model = metadata.get("embedding_model")
        if doc_model is not None and doc_model != self._embedding_model:
            raise EmbeddingMismatchError(
                f"Index uses {self._embedding_model}, document used {doc_model}"
            )
        self._docs[doc_id] = (text, list(embedding), dict(metadata))

    def delete(self, doc_id: str) -> None:
        self._docs.pop(doc_id, None)
        self._rules.pop(doc_id, None)

    def ingest_rules(self, rules: Sequence[SecurityRule]) -> int:
        """Idempotently ingest validated rules; updates changed rules in place."""
        validated = validate_rules(rules)
        for rule in validated:
            text = rule_to_search_text(rule)
            vec = deterministic_embed(text, dim=self._vector_dim)
            meta: dict[str, Any] = {
                "rule_id": rule.id,
                "version": rule.version,
                "area": rule.area.value,
                "severity": rule.severity.value,
                "languages": list(rule.languages),
                "deleted": rule.deleted,
                "embedding_model": self._embedding_model,
            }
            self.upsert(rule.id, text, vec, meta)
            self._rules[rule.id] = rule
        return len(validated)

    def get_rule(self, rule_id: str) -> SecurityRule | None:
        return self._rules.get(rule_id)

    def _matches_filters(self, meta: dict[str, Any], filters: dict[str, Any] | None) -> bool:
        if not filters:
            return True
        for key, expected in filters.items():
            actual = meta.get(key)
            if isinstance(expected, list):
                if isinstance(actual, list):
                    if not any(item in actual for item in expected):
                        return False
                elif actual not in expected:
                    return False
            elif isinstance(actual, list):
                if expected not in actual:
                    return False
            elif actual != expected:
                return False
        return True

    def search(
        self,
        query: str,
        query_embedding: Sequence[float],
        *,
        top_k: int = 5,
        filters: dict[str, Any] | None = None,
    ) -> list[SearchHit]:
        if len(query_embedding) != self._vector_dim:
            raise EmbeddingMismatchError(
                f"Expected query dim {self._vector_dim}, got {len(query_embedding)}"
            )
        candidates = [
            (doc_id, text, vec, meta)
            for doc_id, (text, vec, meta) in self._docs.items()
            if meta.get("deleted") is not True and self._matches_filters(meta, filters)
        ]
        if not candidates:
            return []

        q_vec = list(query_embedding)
        q_tokens = tokenize(query)

        # Vector ranking
        vec_scores = [
            (doc_id, max(0.0, cosine_similarity(q_vec, vec)))
            for doc_id, _t, vec, _m in candidates
        ]
        vec_scores.sort(key=lambda pair: (-pair[1], pair[0]))
        vec_rank = {doc_id: rank for rank, (doc_id, _s) in enumerate(vec_scores, start=1)}

        # BM25 keyword ranking
        doc_tokens = {doc_id: tokenize(text) for doc_id, text, _v, _m in candidates}
        avg_len = max(1.0, sum(len(ts) for ts in doc_tokens.values()) / len(candidates))
        n_docs = len(candidates)
        df: Counter[str] = Counter()
        for ts in doc_tokens.values():
            for t in set(ts):
                df[t] += 1

        bm25_scores: list[tuple[str, float]] = []
        for doc_id, _t, _v, _m in candidates:
            ts = doc_tokens[doc_id]
            tf = Counter(ts)
            dl = len(ts)
            score = 0.0
            for qt in q_tokens:
                if tf[qt] == 0:
                    continue
                idf = math.log((n_docs - df[qt] + 0.5) / (df[qt] + 0.5) + 1.0)
                k1, b = 1.5, 0.75
                denom = tf[qt] + k1 * (1.0 - b + b * dl / avg_len)
                score += idf * (tf[qt] * (k1 + 1.0)) / denom
            bm25_scores.append((doc_id, score))
        bm25_scores.sort(key=lambda pair: (-pair[1], pair[0]))
        bm25_rank = {doc_id: rank for rank, (doc_id, _s) in enumerate(bm25_scores, start=1)}

        # Reciprocal Rank Fusion (RRF)
        doc_map = {doc_id: (text, meta) for doc_id, text, _v, meta in candidates}
        rrf_k = 60.0
        fused: list[SearchHit] = []
        for doc_id in doc_map:
            text, meta = doc_map[doc_id]
            rrf = (1.0 / (rrf_k + vec_rank[doc_id])) + (1.0 / (rrf_k + bm25_rank[doc_id]))
            norm_score = min(1.0, round(rrf * (rrf_k + 1.0) / 2.0, 6))
            fused.append(SearchHit(doc_id=doc_id, score=norm_score, text=text, metadata=meta))
        fused.sort(key=lambda h: (-h.score, h.doc_id))
        return fused[:top_k]

    def search_rules(
        self,
        query: str,
        *,
        top_k: int = 5,
        language: str | None = None,
        area: str | None = None,
    ) -> list[tuple[SecurityRule, float]]:
        filters: dict[str, Any] = {}
        if language:
            filters["languages"] = language.lower()
        if area:
            filters["area"] = area
        q_vec = deterministic_embed(query, dim=self._vector_dim)
        hits = self.search(query, q_vec, top_k=top_k, filters=filters or None)
        results: list[tuple[SecurityRule, float]] = []
        for h in hits:
            rule = self._rules.get(h.doc_id)
            if rule is not None and not rule.deleted:
                results.append((rule, h.score))
        return results
