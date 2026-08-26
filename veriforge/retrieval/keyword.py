"""BM25 keyword search (spec §7.5 — exact terms, identifiers, error codes).

Okapi BM25 implemented in-memory and dependency-free. Keyword search matters
for technical knowledge: exact function names, endpoint paths, versions and
error messages are often missed by dense embeddings alone.
"""

from __future__ import annotations

import math
import re
from typing import Any

from veriforge.core.schema import Chunk
from veriforge.retrieval.evidence import EvidenceItem, evidence_from_chunk
from veriforge.retrieval.filters import matches_filters as _matches

_TOKEN = re.compile(r"[a-z0-9_/.-]{2,}")


def tokenize(text: str) -> list[str]:
    # Strip edge punctuation so "/v1/payments." matches "/v1/payments".
    return [t.strip("./-_") for t in _TOKEN.findall(text.lower()) if len(t.strip("./-_")) >= 2]


class BM25Index:
    """Okapi BM25 with k1=1.5, b=0.75 (standard defaults)."""

    def __init__(self, k1: float = 1.5, b: float = 0.75) -> None:
        self.k1 = k1
        self.b = b
        self._chunks: dict[str, Chunk] = {}
        self._doc_tokens: dict[str, list[str]] = {}
        self._tf: dict[str, dict[str, int]] = {}
        self._df: dict[str, int] = {}
        self._total_len = 0
        self._avgdl: float = 0.0

    # -- indexing ---------------------------------------------------------------
    def add(self, chunk: Chunk) -> None:
        tokens = tokenize(chunk.text)
        previous = self._doc_tokens.get(chunk.chunk_id)
        if previous is not None:
            self._total_len -= len(previous)
            for term in set(previous):
                self._df[term] = max(0, self._df.get(term, 1) - 1)
        tf: dict[str, int] = {}
        for token in tokens:
            tf[token] = tf.get(token, 0) + 1
        self._total_len += len(tokens)
        self._chunks[chunk.chunk_id] = chunk
        self._doc_tokens[chunk.chunk_id] = tokens
        self._tf[chunk.chunk_id] = tf
        for term in tf:
            self._df[term] = self._df.get(term, 0) + 1
        self._avgdl = self._total_len / max(1, len(self._doc_tokens))

    def add_many(self, chunks: list[Chunk]) -> None:
        for chunk in chunks:
            self.add(chunk)

    def get(self, chunk_id: str) -> Chunk | None:
        return self._chunks.get(chunk_id)

    def remove(self, chunk_id: str) -> None:
        tokens = self._doc_tokens.pop(chunk_id, [])
        tf = self._tf.pop(chunk_id, {})
        existed = self._chunks.pop(chunk_id, None) is not None
        if not existed:
            return
        self._total_len -= len(tokens)
        for term in tf:
            self._df[term] = max(0, self._df.get(term, 1) - 1)
        self._avgdl = self._total_len / max(1, len(self._doc_tokens))

    def __len__(self) -> int:
        return len(self._chunks)

    # -- search ---------------------------------------------------------------
    def _idf(self, term: str) -> float:
        n = len(self._chunks)
        df = self._df.get(term, 0)
        if df == 0:
            return 0.0
        return math.log(1 + (n - df + 0.5) / (df + 0.5))

    def score(self, query: str, chunk_id: str) -> float:
        tf = self._tf.get(chunk_id)
        if not tf:
            return 0.0
        doc_len = len(self._doc_tokens[chunk_id])
        total = 0.0
        for term in tokenize(query):
            term_tf = tf.get(term, 0)
            if term_tf == 0:
                continue
            idf = self._idf(term)
            denom = term_tf + self.k1 * (1 - self.b + self.b * doc_len / max(1.0, self._avgdl))
            total += idf * (term_tf * (self.k1 + 1)) / denom
        return total

    def search(self, query: str, top_k: int = 10, filters: dict[str, Any] | None = None) -> list[tuple[float, Chunk]]:
        query_terms = set(tokenize(query))
        if not query_terms:
            return []
        scored: list[tuple[float, Chunk]] = []
        for chunk_id, chunk in self._chunks.items():
            if filters and not _matches(chunk, filters):
                continue
            # Only score docs containing at least one query term (fast path).
            doc_tf = self._tf.get(chunk_id, {})
            if not any(term in doc_tf for term in query_terms):
                continue
            score = self.score(query, chunk_id)
            if score > 0:
                scored.append((score, chunk))
        scored.sort(key=lambda pair: -pair[0])
        return scored[:top_k]

    def search_evidence(self, query: str, top_k: int = 10, filters: dict[str, Any] | None = None) -> list[EvidenceItem]:
        results = self.search(query, top_k, filters)
        if not results:
            return []
        top_score = results[0][0]
        return [
            evidence_from_chunk(chunk, keyword_score=score / top_score if top_score else 0.0)
            for score, chunk in results
        ]
