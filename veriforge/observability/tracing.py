"""Distributed tracing (spec §12.1, FR-008).

Every request owns one root :class:`Trace` with child spans for retrieval,
model calls, agent transitions, tool calls and verification. Traces persist
to JSONL and can optionally be exported to an OpenTelemetry-compatible
endpoint (OTLP/HTTP JSON) when ``OTEL_EXPORTER_OTLP_ENDPOINT`` is set.
"""

from __future__ import annotations

import json
import logging
import os
import uuid
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import UTC, datetime
from typing import Any

from pydantic import BaseModel, Field

from veriforge.core.ids import new_id
from veriforge.core.store import JsonlStore

logger = logging.getLogger(__name__)


def _now() -> str:
    return datetime.now(UTC).isoformat()


class Span(BaseModel):
    span_id: str = Field(default_factory=lambda: new_id("span"))
    trace_id: str
    parent_span_id: str | None = None
    name: str
    kind: str = "system"  # system | retrieval | model | agent | tool | verify
    status: str = "ok"  # ok | error | budget_exceeded
    started_at: str = Field(default_factory=_now)
    ended_at: str | None = None
    duration_ms: float | None = None
    attributes: dict[str, Any] = Field(default_factory=dict)


class Trace(BaseModel):
    trace_id: str = Field(default_factory=lambda: new_id("trace"))
    request_id: str | None = None
    name: str = "request"
    status: str = "running"
    started_at: str = Field(default_factory=_now)
    ended_at: str | None = None
    spans: list[Span] = Field(default_factory=list)
    metadata: dict[str, Any] = Field(default_factory=dict)

    # -- span management ---------------------------------------------------------
    def start_span(
        self,
        name: str,
        kind: str = "system",
        parent_span_id: str | None = None,
        **attributes: Any,
    ) -> Span:
        span = Span(trace_id=self.trace_id, parent_span_id=parent_span_id, name=name, kind=kind, attributes=attributes)
        self.spans.append(span)
        return span

    def end_span(self, span: Span, status: str = "ok", **attributes: Any) -> None:
        span.ended_at = _now()
        span.status = status
        span.attributes.update(attributes)
        if span.started_at:
            start = datetime.fromisoformat(span.started_at)
            span.duration_ms = round((datetime.now(UTC) - start).total_seconds() * 1000, 2)

    @contextmanager
    def span(self, name: str, kind: str = "system", **attributes: Any) -> Iterator[Span]:
        span = self.start_span(name, kind, **attributes)
        try:
            yield span
        except Exception as exc:  # record and re-raise
            self.end_span(span, status="error", error=str(exc))
            raise
        else:
            if span.status == "ok":
                self.end_span(span)

    def finish(self, status: str = "completed", **metadata: Any) -> None:
        self.ended_at = _now()
        self.status = status
        self.metadata.update(metadata)

    # -- derived stats ---------------------------------------------------------
    def latency_ms(self) -> float | None:
        if not self.ended_at:
            return None
        start = datetime.fromisoformat(self.started_at)
        return round((datetime.fromisoformat(self.ended_at) - start).total_seconds() * 1000, 2)

    def tokens(self) -> dict[str, int]:
        input_t = sum(int(s.attributes.get("input_tokens", 0)) for s in self.spans if s.kind == "model")
        output_t = sum(int(s.attributes.get("output_tokens", 0)) for s in self.spans if s.kind == "model")
        return {"input_tokens": input_t, "output_tokens": output_t, "total_tokens": input_t + output_t}

    def cost_usd(self) -> float:
        return round(sum(float(s.attributes.get("estimated_cost_usd", 0.0)) for s in self.spans), 6)

    def model_calls(self) -> int:
        return sum(1 for s in self.spans if s.kind == "model")


class TraceStore:
    """Persists traces; optional OTLP export."""

    def __init__(self, store: JsonlStore, otlp_endpoint: str | None = None) -> None:
        self.store = store
        self.otlp_endpoint = otlp_endpoint or os.environ.get("OTEL_EXPORTER_OTLP_ENDPOINT")

    def save(self, trace: Trace) -> None:
        self.store.put(json.loads(trace.model_dump_json()))
        if self.otlp_endpoint:
            self._export_otlp(trace)

    def get(self, trace_id: str) -> Trace | None:
        row = self.store.get(trace_id)
        return Trace.model_validate(row) if row else None

    def recent(self, limit: int = 50, offset: int = 0) -> list[Trace]:
        rows = sorted(self.store.all(), key=lambda r: r.get("started_at", ""), reverse=True)
        page = rows[offset : offset + limit]
        return [Trace.model_validate(r) for r in page]

    def _export_otlp(self, trace: Trace) -> None:  # pragma: no cover - network
        try:
            import httpx

            resource_spans = {
                "resourceSpans": [
                    {
                        "scopeSpans": [
                            {
                                "spans": [
                                    {
                                        "traceId": uuid.uuid5(uuid.NAMESPACE_DNS, trace.trace_id).hex,
                                        "spanId": uuid.uuid5(uuid.NAMESPACE_DNS, s.span_id).hex[:16],
                                        "name": s.name,
                                        "kind": 1,
                                        "attributes": [
                                            {"key": k, "value": {"stringValue": str(v)}}
                                            for k, v in s.attributes.items()
                                        ],
                                    }
                                    for s in trace.spans
                                ]
                            }
                        ]
                    }
                ]
            }
            httpx.post(
                f"{self.otlp_endpoint.rstrip('/')}/v1/traces",
                json=resource_spans,
                timeout=2.0,
            )
        except Exception:  # noqa: BLE001 - observability must never break the request path
            logger.warning("OTLP trace export to %s failed", self.otlp_endpoint, exc_info=True)


def new_trace(name: str = "request", request_id: str | None = None) -> Trace:
    return Trace(name=name, request_id=request_id or new_id("req"))
