"""Hybrid retrieval: fuse dense + keyword with Reciprocal Rank Fusion (RRF).

RRF is parameter-light and robust: ``score = sum(1 / (k + rank_i))`` across
result lists. We then blend in freshness/authority per spec §7.5.
"""

from __future__ import annotations

from typing import Any

from veriforge.retrieval.dense import VectorStore
from veriforge.retrieval.evidence import EvidenceItem
from veriforge.retrieval.keyword import BM25Index

RRF_K = 60.0


class HybridRetriever:
    def __init__(self, vector_store: VectorStore, keyword_index: BM25Index) -> None:
        self.vector_store = vector_store
        self.keyword_index = keyword_index

    def retrieve(
        self,
        query: str,
        top_k: int = 10,
        filters: dict[str, Any] | None = None,
        mode: str = "hybrid",
        candidate_multiplier: int = 3,
    ) -> list[EvidenceItem]:
        """Return fused evidence items ranked by RRF over dense + keyword."""
        n_candidates = max(top_k * candidate_multiplier, top_k)
        items: dict[str, EvidenceItem] = {}
        rrf: dict[str, float] = {}
        sources: dict[str, set[str]] = {}

        if mode in ("dense", "hybrid"):
            for rank, item in enumerate(self.vector_store.search_evidence(query, n_candidates, filters)):
                items[item.chunk_id] = item
                rrf[item.chunk_id] = rrf.get(item.chunk_id, 0.0) + 1.0 / (RRF_K + rank + 1)
                sources.setdefault(item.chunk_id, set()).add("dense")

        if mode in ("keyword", "hybrid"):
            for rank, item in enumerate(self.keyword_index.search_evidence(query, n_candidates, filters)):
                if item.chunk_id not in items:
                    items[item.chunk_id] = item
                else:
                    items[item.chunk_id].keyword_score = item.keyword_score
                rrf[item.chunk_id] = rrf.get(item.chunk_id, 0.0) + 1.0 / (RRF_K + rank + 1)
                sources.setdefault(item.chunk_id, set()).add("keyword")

        fused = []
        for chunk_id, item in items.items():
            item.relevance_score = rrf[chunk_id]
            item.metadata["retrieval_sources"] = sorted(sources.get(chunk_id, set()))
            fused.append(item)

        # Normalize RRF to [0,1] for downstream scoring.
        max_rrf = max((i.relevance_score for i in fused), default=0.0)
        if max_rrf > 0:
            for item in fused:
                item.relevance_score = item.relevance_score / max_rrf

        fused.sort(key=lambda i: -i.relevance_score)
        return fused[:top_k]
