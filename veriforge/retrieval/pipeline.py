"""Retrieval pipeline: the full §7.5 evidence path.

query → (optional rewrite) → dense + BM25 → RRF fusion → graph expansion →
injection scan → rerank → agreement → final evidence score → EvidenceSet.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

from veriforge.core.config import RetrievalConfig, SecurityConfig
from veriforge.retrieval.evidence import EvidenceItem, EvidenceSet
from veriforge.retrieval.graph_expand import graph_related_chunk_ids
from veriforge.retrieval.hybrid import HybridRetriever
from veriforge.retrieval.reranking import Reranker, agreement_boost, compute_final_scores
from veriforge.retrieval.rewriting import rewrite_query
from veriforge.security.injection import quarantine, scan_for_injection

if TYPE_CHECKING:
    from veriforge.graph.store import GraphStore
    from veriforge.model_gateway.base import ModelGateway
    from veriforge.model_gateway.prompts import PromptRegistry
    from veriforge.observability.tracing import Trace
    from veriforge.retrieval.dense import VectorStore
    from veriforge.retrieval.keyword import BM25Index


class RetrievalPipeline:
    def __init__(
        self,
        vector_store: VectorStore,
        keyword_index: BM25Index,
        *,
        config: RetrievalConfig | None = None,
        security: SecurityConfig | None = None,
        graph: GraphStore | None = None,
        gateway: ModelGateway | None = None,
        registry: PromptRegistry | None = None,
    ) -> None:
        self.config = config or RetrievalConfig()
        self.security = security or SecurityConfig()
        self.hybrid = HybridRetriever(vector_store, keyword_index)
        self.graph = graph
        self.gateway = gateway
        self.registry = registry
        self.reranker = Reranker()

    def retrieve(
        self,
        query: str,
        *,
        project_id: str = "",
        filters: dict[str, Any] | None = None,
        top_k: int | None = None,
        mode: str | None = None,
        use_rewrite: bool = False,
        trace: Trace | None = None,
    ) -> EvidenceSet:
        """Run the full retrieval path and return a scored EvidenceSet."""
        top_k = top_k or self.config.top_k
        mode = mode or self.config.mode
        base_filters = dict(filters or {})
        if project_id and "project_id" not in base_filters:
            base_filters["project_id"] = project_id

        # 1. Query rewriting (optional; costs a model call).
        queries = [query]
        if use_rewrite and self.gateway is not None and self.registry is not None:
            with trace.span("query_rewrite") if trace else _nullctx():
                queries = rewrite_query(self.gateway, self.registry, query, trace=trace)

        # 2. First-pass retrieval: run every subquery, then score-average merge.
        # AI-2 fix: RRF ranks are per subquery (max-normalized to 1.0 in
        # hybrid.py), so a max() over subqueries let a single short subquery
        # promote unrelated chunks to 1.0 and override genuine multi-query
        # agreement. Averaging instead rewards chunks matched by several
        # subqueries and dilutes coincidental single-query hits.
        merged: dict[str, EvidenceItem] = {}
        tracks: dict[str, dict[str, list[float]]] = {}
        for q in queries:
            with (trace.span("retrieve", query=q) if trace else _nullctx()):
                items = self.hybrid.retrieve(q, top_k=top_k * 2, filters=base_filters, mode=mode)
            for item in items:
                merged.setdefault(item.chunk_id, item)
                track = tracks.setdefault(item.chunk_id, {"relevance": [], "semantic": [], "keyword": []})
                track["relevance"].append(item.relevance_score)
                track["semantic"].append(item.semantic_score)
                track["keyword"].append(item.keyword_score)
        n = max(len(queries), 1)
        for chunk_id, item in merged.items():
            track = tracks[chunk_id]
            item.relevance_score = sum(track["relevance"]) / n
            item.semantic_score = sum(track["semantic"]) / n
            item.keyword_score = sum(track["keyword"]) / n
        candidates = list(merged.values())

        # 3. Graph-aware expansion over the first-pass evidence.
        if self.config.graph_expansion and self.graph is not None and candidates:
            with (trace.span("graph_expansion") if trace else _nullctx()):
                expanded = self._expand(candidates, query, project_id, base_filters, top_k)
                for item in expanded:
                    if item.chunk_id not in merged:
                        merged[item.chunk_id] = item
                        candidates.append(item)

        # 4. Injection scan + quarantine on untrusted retrieved text.
        if self.security.injection_scan:
            for item in candidates:
                report = scan_for_injection(item.text)
                item.injection_verdict = report.verdict
                if report.verdict != "clean":
                    item.text = quarantine(item.text)

        # 5. Rerank, agreement, and final weighted score.
        if self.config.rerank:
            with (trace.span("rerank") if trace else _nullctx()):
                self.reranker.rerank(query, candidates)
        agreement_boost(candidates)
        compute_final_scores(candidates, halflife_days=self.config.freshness_halflife_days)

        return EvidenceSet(query=query, items=candidates[:top_k], mode=mode)

    # -- internals ---------------------------------------------------------------
    def _expand(
        self,
        seeds: list[EvidenceItem],
        query: str,
        project_id: str,
        filters: dict[str, Any],
        top_k: int,
    ) -> list[EvidenceItem]:
        from veriforge.retrieval.evidence import evidence_from_chunk

        related_ids = graph_related_chunk_ids(self.graph, query, seeds, project_id=project_id)
        expanded: list[EvidenceItem] = []
        for chunk_id in related_ids:
            chunk = self.hybrid.keyword_index.get(chunk_id) or self.hybrid.vector_store.get(chunk_id)
            if chunk is None:
                continue
            # Respect the caller's filters on expanded chunks too.
            for key, value in filters.items():
                if key == "project_id" and chunk.project_id != value:
                    break
                if key == "document_id" and chunk.document_id != value:
                    break
            else:
                item = evidence_from_chunk(chunk)
                item.metadata["graph_expanded"] = True
                expanded.append(item)
        return expanded[:top_k]


class _nullctx:
    """No-op context manager when no trace is attached."""

    def span(self, name: str, **attributes: Any) -> _nullctx:
        return self

    def __enter__(self) -> _nullctx:
        return self

    def __exit__(self, *exc: object) -> None:
        return None
