"""Platform composition root: wires stores, indexes, gateway and agents.

One call — ``Platform.from_settings()`` — produces a fully connected,
offline-runnable VeriForge instance. The API, CLI and worker all use this.
"""

from __future__ import annotations

from datetime import UTC, datetime

from veriforge.agents.context import AgentContext
from veriforge.agents.graph import InvestigationGraph, InvestigationResult
from veriforge.agents.state import AgentState
from veriforge.core.config import Settings, get_settings
from veriforge.core.ids import new_id
from veriforge.core.store import JsonlStore
from veriforge.graph.contradictions import ContradictionDetector
from veriforge.graph.store import GraphStore
from veriforge.investigation_cache import (
    InvestigationCache,
    cache_key,
    corpus_fingerprint,
    gateway_fingerprint,
)
from veriforge.model_gateway.factory import build_embedder, build_gateway
from veriforge.model_gateway.prompts import PromptRegistry
from veriforge.observability.tracing import Trace, TraceStore, new_trace
from veriforge.retrieval.dense import VectorStore
from veriforge.retrieval.keyword import BM25Index
from veriforge.retrieval.pipeline import RetrievalPipeline
from veriforge.security.policies import ToolPolicy


class Platform:
    """Owns every long-lived VeriForge component."""

    def __init__(self, settings: Settings | None = None) -> None:
        from veriforge.core.config import configure_logging

        configure_logging()
        self.settings = settings or get_settings()
        self.settings.ensure_home()

        # Persistence (each store keyed by its natural id field)
        self.document_store = JsonlStore(self.settings.documents_path, id_field="document_id")
        self.chunk_store = JsonlStore(self.settings.index_path, id_field="chunk_id")
        self.trace_store = TraceStore(JsonlStore(self.settings.traces_path, id_field="trace_id"))
        self.graph = GraphStore(JsonlStore(self.settings.graph_path))
        self.job_store = JsonlStore(self.settings.jobs_path)
        self.project_store = JsonlStore(self.settings.projects_path)
        self.source_store = JsonlStore(self.settings.sources_path)
        self.evaluation_store = JsonlStore(self.settings.evaluations_path)
        from veriforge.observability.feedback import FeedbackStore

        self.feedback_store = FeedbackStore(JsonlStore(self.settings.feedback_path))
        # Result cache (AI-9 part 2): off by default, opt in via
        # VF_INVESTIGATION_CACHE=true. Approval-bound and error runs are
        # never served from it.
        self.investigation_cache = InvestigationCache(
            self.settings.cache_path, enabled=self.settings.cache.enabled
        )

        # Retrieval
        self.embedder = build_embedder(self.settings.gateway)
        self.vector_store = VectorStore(self.embedder)
        self.keyword_index = BM25Index()
        self.pipeline = RetrievalPipeline(
            self.vector_store,
            self.keyword_index,
            config=self.settings.retrieval,
            security=self.settings.security,
            graph=self.graph,
        )

        # Model gateway + prompts
        self.gateway = build_gateway(self.settings.gateway, self.settings.budget)
        self.registry = PromptRegistry()
        self.detector = ContradictionDetector()
        from veriforge.security.approval import DEFAULT_APPROVAL_SECRET

        self.tool_policy = ToolPolicy(
            approval_secret=self.settings.security.secret_key or DEFAULT_APPROVAL_SECRET
        )
        self.action_executor = None  # set by deployments that sandbox actions

        self.load_index()

    # -- index persistence ------------------------------------------------------
    def load_index(self) -> None:
        """Rebuild in-memory indexes from the chunk store (startup).

        Persisted vectors whose embedding model and dimension match the
        current gateway are reused as-is; only missing/stale vectors are
        recomputed, so a restart no longer re-embeds the whole corpus.
        """
        from veriforge.core.schema import Chunk

        chunks = [Chunk.model_validate(raw) for raw in self.chunk_store.all()]
        if not chunks:
            return
        expected_dim = len(self.embedder.embed_one(chunks[0].text))
        def _is_fresh(c: Chunk) -> bool:
            return bool(c.vector) and len(c.vector) == expected_dim and (
                c.embedding_model == self.settings.gateway.embedding_model
            )
        stale = [c for c in chunks if not _is_fresh(c)]
        if stale:
            vectors = self.embedder.embed([c.text for c in stale])
            reembedded: dict[str, Chunk] = {}
            for chunk, vector in zip(stale, vectors, strict=True):
                updated = chunk.model_copy(
                    update={
                        "vector": vector,
                        "embedding_model": self.settings.gateway.embedding_model,
                    }
                )
                self.chunk_store.put(updated.model_dump(mode="json"))
                reembedded[chunk.chunk_id] = updated
            chunks = [reembedded.get(c.chunk_id, c) for c in chunks]
        self.keyword_index.add_many(chunks)
        for chunk in chunks:
            self.vector_store.add(chunk, vector=chunk.vector)

    def index_chunk(self, chunk) -> None:  # veriforge.core.schema.Chunk
        vector = chunk.vector or self.embedder.embed_one(chunk.text)
        stored = chunk.model_copy(
            update={"vector": vector, "embedding_model": self.settings.gateway.embedding_model}
        )
        self.chunk_store.put(stored.model_dump(mode="json"))
        self.keyword_index.add(chunk)
        self.vector_store.add(chunk, vector=vector)

    def index_chunks(self, chunks) -> None:
        """Batch-index chunks with one embedding call and one durable write."""
        if not chunks:
            return
        vectors = self.embedder.embed([c.text for c in chunks])
        stored = [
            c.model_copy(
                update={"vector": v, "embedding_model": self.settings.gateway.embedding_model}
            )
            for c, v in zip(chunks, vectors, strict=True)
        ]
        self.chunk_store.put_many([s.model_dump(mode="json") for s in stored])
        for s, v in zip(stored, vectors, strict=True):
            self.keyword_index.add(s)
            self.vector_store.add(s, vector=v)

    def deindex_chunk(self, chunk_id: str) -> None:
        self.chunk_store.delete(chunk_id)
        self.keyword_index.remove(chunk_id)
        self.vector_store.remove(chunk_id)
        self.graph.prune_chunk(chunk_id)

    # -- investigation -----------------------------------------------------------
    def context(self, trace: Trace | None = None, **extra) -> AgentContext:
        return AgentContext(
            gateway=self.gateway,
            registry=self.registry,
            pipeline=self.pipeline,
            settings=self.settings,
            graph=self.graph,
            detector=self.detector,
            tool_policy=self.tool_policy,
            trace=trace,
            extra=extra,
        )

    def investigate(
        self,
        question: str,
        *,
        project_id: str = "",
        trace: Trace | None = None,
        approval_token: str | None = None,
        action_executor=None,
    ) -> InvestigationResult:
        """Run the full multi-agent verification pipeline for one question.

        With the result cache enabled (``VF_INVESTIGATION_CACHE=true``), a
        read-only question whose corpus and model config are unchanged is
        served from a prior verified result instead of re-running the
        pipeline; every served copy still gets a fresh investigation id and
        trace. Approval-bound runs and runs that errored are always fresh.
        """
        cache_ctx = self._cache_context(question, project_id)
        if cache_ctx is not None:
            key, corpus_fp, gateway_fp = cache_ctx
            cached = self.investigation_cache.get(key, corpus_fp, gateway_fp)
            if cached is not None:
                return self._serve_cached(cached, question, project_id, trace)

        state = AgentState(question=question, project_id=project_id)
        # Budget is per-request (spec §12.2): each investigation gets its own
        # BudgetState so concurrent runs on the shared gateway don't collide.
        ctx = self.context(
            trace=trace,
            budget=self.gateway.new_request_budget(),
            approval_token=approval_token,
        )
        if action_executor is not None:
            self.action_executor = action_executor
        graph = InvestigationGraph(action_executor=self.action_executor)
        state = graph.run(state, ctx)

        latency_ms = ctx.extra.get("latency_ms", 0.0)
        result = InvestigationResult.from_state(
            state,
            latency_ms,
            trace_id=trace.trace_id if trace else None,
            internal_error=bool(ctx.extra.get("internal_error")),
        )
        result = self._redact_outputs(result)

        # Persist the trace + result for observability.
        if trace is not None:
            self.trace_store.save(trace)
        self._persist_investigation_row(state.investigation_id, question, project_id, result, state.created_at)

        # Cache the verified result only when the run completed cleanly — an
        # errored abstention must never be replayed as if it were evidence.
        if cache_ctx is not None and state.error is None:
            key, corpus_fp, gateway_fp = cache_ctx
            self.investigation_cache.put(key, result, corpus_fp, gateway_fp)
        return result

    # -- investigation cache (AI-9 part 2) -------------------------------------------
    def _cache_context(self, question: str, project_id: str) -> tuple[str, str, str] | None:
        """(cache_key, corpus_fp, gateway_fp), or None when caching is disabled."""
        if not self.investigation_cache.enabled:
            return None
        corpus_fp = self._corpus_fingerprint(project_id)
        gateway_fp = gateway_fingerprint(self.settings)
        return cache_key(question, project_id, gateway_fp, corpus_fp), corpus_fp, gateway_fp

    def _corpus_fingerprint(self, project_id: str) -> str:
        """Sorted content hashes of the project's documents.

        Ingestion is content-hash keyed (S-7), so any add/edit/delete that
        changes the corpus changes this fingerprint and evicts every cached
        answer computed against the old corpus.
        """
        docs = [row for row in self.document_store.all() if row.get("project_id") == project_id]
        return corpus_fingerprint(docs)

    def _serve_cached(
        self,
        cached: InvestigationResult,
        question: str,
        project_id: str,
        trace: Trace | None,
    ) -> InvestigationResult:
        """Serve a cached verified result under a fresh investigation identity.

        The verified content (status, answer, evidence chain) is served
        byte-for-byte from the cache; the observation identity (id, trace,
        latency) is fresh so the repeated request stays observable.
        """
        source_id = cached.investigation_id
        fresh = cached.model_copy(update={
            "investigation_id": new_id("inv"),
            "trace_id": trace.trace_id if trace else None,
            "latency_ms": 0.0,
        })
        if trace is not None:
            span = trace.start_span("cache.hit", kind="system", source_investigation_id=source_id)
            trace.end_span(span)
            trace.finish(status="completed", investigation=fresh.investigation_id)
            self.trace_store.save(trace)
        self._persist_investigation_row(
            fresh.investigation_id, question, project_id, fresh,
            datetime.now(UTC).isoformat(), {"cached_from": source_id},
        )
        return fresh

    def _persist_investigation_row(
        self,
        investigation_id: str,
        question: str,
        project_id: str,
        result: InvestigationResult,
        created_at: str,
        extra: dict | None = None,
    ) -> None:
        """Job-store row so GET /api/v1/investigations/{id} can serve the full state."""
        job_row = {
            "id": investigation_id,
            "kind": "investigation",
            "status": result.status,
            "question": question,
            "project_id": project_id,
            "created_at": created_at,
            "confidence": result.confidence,
            "latency_ms": round(result.latency_ms, 1),
        }
        if extra:
            job_row.update(extra)
        job_row.update(result.model_dump(mode="json"))
        self.job_store.put(job_row)

    def new_investigation_trace(self, question: str) -> Trace:
        return new_trace(name="investigation", request_id=None)

    def _redact_outputs(self, result: InvestigationResult) -> InvestigationResult:
        """§17.5 output redaction: scrub PII/secrets from every user-visible field
        at the result boundary. Claims and verdicts are model output *derived
        from chunk text* — they can paraphrase sensitive data (emails, tokens)
        verbatim — so they must be scrubbed too, not just the answer/excerpts."""
        if not self.settings.security.pii_redaction:
            return result
        from veriforge.security.pii import redact_pii
        from veriforge.security.secrets import redact_secrets

        def scrub(text: str) -> str:
            if not text:
                return text
            return redact_secrets(redact_pii(text)[0])[0]

        result.answer = scrub(result.answer)
        result.abstention_reason = scrub(result.abstention_reason or "") or None
        for cit in result.citations:
            cit.excerpt = scrub(cit.excerpt)
        for claim in result.claims:
            if isinstance(claim, dict) and isinstance(claim.get("claim"), str):
                claim["claim"] = scrub(claim["claim"])
            if isinstance(claim, dict) and isinstance(claim.get("evidence_excerpt"), str):
                claim["evidence_excerpt"] = scrub(claim["evidence_excerpt"])
        for verdict in result.verdicts:
            if isinstance(verdict, dict) and isinstance(verdict.get("reasoning"), str):
                verdict["reasoning"] = scrub(verdict["reasoning"])
        if isinstance(result.pending_action, dict):
            result.pending_action["description"] = scrub(result.pending_action.get("description", ""))
        return result


def get_platform() -> Platform:
    """Process-wide platform instance (API + CLI share this)."""
    global _PLATFORM
    if _PLATFORM is None:
        _PLATFORM = Platform()
    return _PLATFORM


_PLATFORM: Platform | None = None
