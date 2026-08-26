"""Operational and quality metrics aggregation (spec §18).

Metrics are computed from traces, feedback and evaluation runs rather than
pushed to an external collector, keeping local mode dependency-free. A
Prometheus endpoint can scrape the :meth:`MetricsCollector.snapshot` output.
"""

from __future__ import annotations

from collections import defaultdict
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from veriforge.investigation_cache import InvestigationCache
    from veriforge.observability.feedback import FeedbackStore
    from veriforge.observability.tracing import TraceStore


class MetricsCollector:
    def __init__(
        self,
        trace_store: TraceStore,
        feedback_store: FeedbackStore,
        cache: InvestigationCache | None = None,
    ) -> None:
        self.trace_store = trace_store
        self.feedback_store = feedback_store
        self.cache = cache

    def snapshot(self) -> dict:
        traces = self.trace_store.recent(limit=500)
        by_kind: dict[str, int] = defaultdict(int)
        statuses: dict[str, int] = defaultdict(int)
        total_latency = 0.0
        latency_count = 0
        total_cost = 0.0
        total_tokens = 0
        empty_retrieval = 0
        retrieval_count = 0
        abstentions = 0

        for trace in traces:
            statuses[trace.status] += 1
            lat = trace.latency_ms()
            if lat is not None:
                total_latency += lat
                latency_count += 1
            total_cost += trace.cost_usd()
            total_tokens += trace.tokens()["total_tokens"]
            for span in trace.spans:
                by_kind[span.kind] += 1
                if span.kind == "retrieval":
                    retrieval_count += 1
                    if int(span.attributes.get("results", 0)) == 0:
                        empty_retrieval += 1
            if trace.metadata.get("abstained"):
                abstentions += 1

        return {
            "requests": {
                "total": len(traces),
                "by_status": dict(statuses),
                "avg_latency_ms": round(total_latency / latency_count, 2) if latency_count else None,
                "abstention_rate": round(abstentions / len(traces), 3) if traces else 0.0,
            },
            "models": {
                "total_tokens": total_tokens,
                "total_estimated_cost_usd": round(total_cost, 4),
                "calls_by_kind": dict(by_kind),
            },
            "retrieval": {
                "queries": retrieval_count,
                "empty_rate": round(empty_retrieval / retrieval_count, 3) if retrieval_count else 0.0,
            },
            "feedback": {
                "by_category": self.feedback_store.category_counts(),
                "review_queue": self._feedback_review_count(),
            },
            "cache": self._cache_stats(),
        }

    def _cache_stats(self) -> dict:
        """Result-cache health (AI-9 part 2): disabled stores report zero by default."""
        if self.cache is None:
            return {"enabled": False, "entries": 0, "by_status": {}}
        try:
            return self.cache.stats()
        except Exception:  # noqa: BLE001 - cache stats must never break /metrics
            return {"enabled": self.cache.enabled, "entries": 0, "by_status": {}}

    def _feedback_review_count(self) -> int:
        """How many open feedback entries are waiting for golden-promotion review (AI-9)."""
        from veriforge.evaluation.feedback_pool import candidate

        try:
            return sum(1 for e in self.feedback_store.all() if candidate(e))
        except Exception:  # noqa: BLE001 - review stats must never break /metrics
            return 0
