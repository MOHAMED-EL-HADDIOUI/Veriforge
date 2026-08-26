"""Dense vector search (spec §7.5).

Local-first in-memory vector store with cosine similarity and metadata
filtering; the same interface can be backed by Qdrant/pgvector in Docker
Compose mode. Vectors persist in the JSONL index via the chunk store.
"""

from __future__ import annotations

import math
from typing import Any

from veriforge.core.schema import Chunk
from veriforge.model_gateway.base import EmbeddingProvider
from veriforge.retrieval.evidence import EvidenceItem, evidence_from_chunk
from veriforge.retrieval.filters import matches_filters as _matches


def cosine(a: list[float], b: list[float]) -> float:
    if len(a) != len(b):
        raise ValueError(
            f"embedding dimension mismatch: query has {len(a)} dims, index has {len(b)} — "
            "the corpus was embedded with a different model; delete VF_HOME (or the "
            "chunk vectors) to re-index"
        )
    dot = sum(x * y for x, y in zip(a, b, strict=True))
    na = math.sqrt(sum(x * x for x in a))
    nb = math.sqrt(sum(x * x for x in b))
    if na == 0 or nb == 0:
        return 0.0
    return dot / (na * nb)


class VectorStore:
    def __init__(self, embedder: EmbeddingProvider) -> None:
        self.embedder = embedder
        self._vectors: dict[str, list[float]] = {}
        self._chunks: dict[str, Chunk] = {}

    # -- indexing ---------------------------------------------------------------
    def add(self, chunk: Chunk, vector: list[float] | None = None) -> None:
        if vector is None:
            vector = self.embedder.embed_one(chunk.text)
        self._vectors[chunk.chunk_id] = vector
        self._chunks[chunk.chunk_id] = chunk

    def add_many(self, chunks: list[Chunk]) -> None:
        if not chunks:
            return
        vectors = self.embedder.embed([c.text for c in chunks])
        for chunk, vector in zip(chunks, vectors, strict=True):
            self._vectors[chunk.chunk_id] = vector
            self._chunks[chunk.chunk_id] = chunk

    def get(self, chunk_id: str) -> Chunk | None:
        return self._chunks.get(chunk_id)

    def remove(self, chunk_id: str) -> None:
        self._vectors.pop(chunk_id, None)
        self._chunks.pop(chunk_id, None)

    def __len__(self) -> int:
        return len(self._vectors)

    # -- search ---------------------------------------------------------------
    def search(
        self,
        query: str,
        top_k: int = 10,
        filters: dict[str, Any] | None = None,
    ) -> list[tuple[float, Chunk]]:
        if not self._vectors:
            return []
        query_vec = self.embedder.embed_one(query)
        scored: list[tuple[float, Chunk]] = []
        for chunk_id, vector in self._vectors.items():
            chunk = self._chunks[chunk_id]
            if filters and not _matches(chunk, filters):
                continue
            scored.append((cosine(query_vec, vector), chunk))
        scored.sort(key=lambda pair: -pair[0])
        return scored[:top_k]

    def search_evidence(self, query: str, top_k: int = 10, filters: dict[str, Any] | None = None) -> list[EvidenceItem]:
        results = []
        for score, chunk in self.search(query, top_k, filters):
            results.append(evidence_from_chunk(chunk, semantic_score=max(0.0, score)))
        return results
