"""FastAPI application: the typed HTTP gateway over the VeriForge platform (spec §7.2).

``create_app()`` returns a fully wired application. Routes never re-shape the
evidence chain — responses are the platform's own serializable models, so what
a client receives is byte-for-byte what the pipeline produced (spec §7.2).

Design notes:
- Investigations run synchronously inside the request (they are bounded by
  per-request token budgets, spec §12.2). The result is persisted by
  ``Platform.investigate`` and served again from ``GET /investigations/{id}``.
- Long-running work (source sync, evaluation runs) executes in daemon threads
  with a job row in the job store; clients poll ``GET /jobs/{job_id}``.
"""

from __future__ import annotations

import logging
import threading
import time
from datetime import UTC, datetime
from typing import Any

from fastapi import FastAPI, HTTPException, Query, Request, status
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse

from veriforge import __version__
from veriforge.api.schemas import (
    ApprovalIssueRequest,
    EvaluationRunRequest,
    FeedbackRequest,
    HealthResponse,
    InvestigationRequest,
    ProjectCreate,
    SearchRequest,
    SourceCreate,
    SourceSync,
)
from veriforge.core.ids import new_id
from veriforge.evaluation.harness import EvalRunner
from veriforge.ingestion.pipeline import IngestionPipeline
from veriforge.observability.feedback import FeedbackEntry
from veriforge.observability.metrics import MetricsCollector
from veriforge.observability.tracing import new_trace
from veriforge.platform import Platform

logger = logging.getLogger("veriforge.api")

_VALID_CONNECTORS = ("file", "url", "openapi", "github_repository", "github_issue", "github_pull_request")

_SENSITIVE_CONFIG_KEYS = ("token", "api_key", "apikey", "password", "secret", "authorization")

_SECURITY_HEADERS = {
    "X-Content-Type-Options": "nosniff",
    "X-Frame-Options": "DENY",
    "Referrer-Policy": "same-origin",
    "Content-Security-Policy": "default-src 'self'; script-src 'self' 'unsafe-inline'; style-src 'self' 'unsafe-inline'; img-src 'self' data:",
}


def _now() -> str:
    return datetime.now(UTC).isoformat()


def _mask_config(config: dict[str, Any] | None) -> dict[str, Any]:
    """Never echo source credentials back to clients (§13.1)."""
    if not isinstance(config, dict):
        return {}
    masked = {}
    for key, value in config.items():
        if any(marker in key.lower() for marker in _SENSITIVE_CONFIG_KEYS) and value:
            masked[key] = "***"
        else:
            masked[key] = value
    return masked


def _not_found(kind: str, identifier: str) -> HTTPException:
    return HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=f"{kind} not found: {identifier}")


def create_app(platform: Platform | None = None) -> FastAPI:
    """Build the FastAPI app around one Platform instance."""
    app = FastAPI(
        title="VeriForge",
        description="Evidence-first autonomous RAGOps platform (spec §7.2)",
        version=__version__,
    )
    app.state.platform = platform

    # -- middleware: request IDs, security headers, auth, rate limiting ----------
    settings = platform.settings if platform is not None else None
    from veriforge.core.config import get_settings as _get_settings

    _cfg = settings or _get_settings()
    _rate_buckets: dict[str, list[float]] = {}
    _rate_lock = threading.Lock()

    @app.middleware("http")
    async def hardening_middleware(request: Request, call_next):
        request_id = request.headers.get("x-request-id") or new_id("req")
        request.state.request_id = request_id
        started = time.perf_counter()

        if _cfg.security.api_key and request.url.path.startswith(("/api/", "/seed")):
            supplied = request.headers.get("x-api-key") or ""
            import hmac as _hmac

            if not _hmac.compare_digest(supplied, _cfg.security.api_key):
                return JSONResponse(
                    status_code=status.HTTP_401_UNAUTHORIZED,
                    content={"error": "missing or invalid X-API-Key"},
                    headers=_SECURITY_HEADERS,
                )

        if (
            _cfg.security.rate_limit_per_minute > 0
            and request.method == "POST"
            and request.url.path.startswith("/api/")
        ):
            client = request.client.host if request.client else "unknown"
            window_start = time.time() - 60.0
            with _rate_lock:
                hits = [t for t in _rate_buckets.get(client, []) if t > window_start]
                if len(hits) >= _cfg.security.rate_limit_per_minute:
                    return JSONResponse(
                        status_code=status.HTTP_429_TOO_MANY_REQUESTS,
                        content={"error": "rate limit exceeded; retry shortly"},
                        headers={**_SECURITY_HEADERS, "Retry-After": "5"},
                    )
                hits.append(time.time())
                _rate_buckets[client] = hits

        response = await call_next(request)
        for header, value in _SECURITY_HEADERS.items():
            response.headers.setdefault(header, value)
        response.headers["X-Request-ID"] = request_id
        response.headers["Server-Timing"] = f"app;dur={round((time.perf_counter() - started) * 1000, 1)}"
        return response

    if _cfg.security.cors_origins:
        from fastapi.middleware.cors import CORSMiddleware

        app.add_middleware(
            CORSMiddleware,
            allow_origins=list(_cfg.security.cors_origins),
            allow_methods=["*"],
            allow_headers=["*"],
        )

    def plat(request: Request) -> Platform:
        return request.app.state.platform

    def _page(rows: list[dict[str, Any]], limit: int, offset: int) -> dict[str, Any]:
        return {"items": rows[offset : offset + limit], "total": len(rows)}

    # -- background job bookkeeping ---------------------------------------------
    def _start_job(kind: str, meta: dict[str, Any], worker) -> str:
        job_id = new_id("job")
        plat0 = app.state.platform
        plat0.job_store.put({
            "id": job_id, "kind": kind, "status": "running", "attempts": 1,
            "created_at": _now(), "updated_at": _now(), **meta,
        })

        def _finish(updates: dict[str, Any]) -> None:
            plat0.job_store.transactional_update(
                job_id, lambda current: {**current, **updates, "updated_at": _now()}
            )

        def _run() -> None:
            try:
                result = worker()
                _finish({"status": "completed", "completed_at": _now(), "result": result})
            except Exception as exc:  # noqa: BLE001 - a worker crash must not kill the API
                logger.exception("job %s (%s) failed", job_id, kind)
                _finish({"status": "failed", "completed_at": _now(), "error": str(exc)})

        threading.Thread(target=_run, daemon=True, name=f"vf-{kind}-{job_id}").start()
        return job_id

    # -- health & metrics --------------------------------------------------------
    @app.get("/readyz", tags=["ops"], include_in_schema=False)
    def readyz() -> dict[str, str]:
        return {"status": "ok"}

    @app.get("/health", response_model=HealthResponse, tags=["ops"])
    def health(request: Request) -> HealthResponse:
        p = plat(request)
        return HealthResponse(
            version=__version__,
            projects=p.project_store.count(),
            documents=p.document_store.count(),
            chunks=p.chunk_store.count(),
        )

    @app.get("/metrics", tags=["ops"])
    def metrics(request: Request) -> dict[str, Any]:
        p = plat(request)
        collector = MetricsCollector(p.trace_store, p.feedback_store, cache=p.investigation_cache)
        return collector.snapshot()

    # -- projects ------------------------------------------------------------------
    @app.post("/api/v1/projects", status_code=status.HTTP_201_CREATED, tags=["projects"])
    def create_project(body: ProjectCreate, request: Request) -> dict[str, Any]:
        row = {
            "id": new_id("proj"),
            "name": body.name,
            "description": body.description,
            "created_at": _now(),
        }
        plat(request).project_store.put(row)
        return row

    @app.get("/api/v1/projects", tags=["projects"])
    def list_projects(
        request: Request,
        limit: int = Query(default=50, ge=1, le=200),
        offset: int = Query(default=0, ge=0),
    ) -> dict[str, Any]:
        rows = plat(request).project_store.all()
        rows.sort(key=lambda r: r.get("created_at", ""), reverse=True)
        return _page(rows, limit, offset)

    @app.get("/api/v1/projects/{project_id}", tags=["projects"])
    def get_project(project_id: str, request: Request) -> dict[str, Any]:
        row = plat(request).project_store.get(project_id)
        if row is None:
            raise _not_found("project", project_id)
        return row

    # -- sources -------------------------------------------------------------------
    @app.post("/api/v1/sources", status_code=status.HTTP_201_CREATED, tags=["sources"])
    def create_source(body: SourceCreate, request: Request) -> dict[str, Any]:
        p = plat(request)
        if p.project_store.get(body.project_id) is None:
            raise _not_found("project", body.project_id)
        if body.kind not in _VALID_CONNECTORS:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                detail=f"unknown connector kind: {body.kind}; expected one of {_VALID_CONNECTORS}",
            )
        # Validate the config schema up front so a documented curl walkthrough
        # either succeeds now or fails fast with an actionable message (S-7):
        # without this, a typo in config only surfaces as a failing sync job.
        from veriforge.ingestion.connectors import ConnectorError, make_connector

        try:
            make_connector(body.kind, body.config)
        except ConnectorError as exc:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail=str(exc)
            ) from exc
        row = {
            "id": new_id("src"),
            "project_id": body.project_id,
            "name": body.name,
            "kind": body.kind,
            "config": body.config,
            "created_at": _now(),
            "last_synced_at": None,
            "last_sync": None,
        }
        p.source_store.put(row)
        row = dict(row, config=_mask_config(row.get("config")))
        return row

    @app.get("/api/v1/sources", tags=["sources"])
    def list_sources(
        request: Request,
        project_id: str = "",
        limit: int = Query(default=50, ge=1, le=200),
        offset: int = Query(default=0, ge=0),
    ) -> dict[str, Any]:
        rows = plat(request).source_store.all()
        if project_id:
            rows = [r for r in rows if r.get("project_id") == project_id]
        rows.sort(key=lambda r: r.get("created_at", ""), reverse=True)
        return _page([{**r, "config": _mask_config(r.get("config"))} for r in rows], limit, offset)

    @app.post("/api/v1/sources/{source_id}/sync", status_code=status.HTTP_202_ACCEPTED, tags=["sources"])
    def sync_source(source_id: str, body: SourceSync, request: Request) -> dict[str, Any]:
        p = plat(request)
        row = p.source_store.get(source_id)
        if row is None:
            raise _not_found("source", source_id)
        project_id = body.project_id or row["project_id"]

        def _sync() -> dict[str, Any]:
            report = IngestionPipeline(p).ingest_source(row["kind"], row["config"], project_id, source_id)
            summary = report.to_dict()
            p.source_store.transactional_update(
                source_id, lambda current: {**current, "last_synced_at": _now(), "last_sync": summary}
            )
            return summary

        job_id = _start_job("source_sync", {"source_id": source_id, "project_id": project_id}, _sync)
        return {"job_id": job_id, "source_id": source_id, "status": "running"}

    # -- jobs ------------------------------------------------------------------------
    @app.get("/api/v1/jobs", tags=["jobs"])
    def list_jobs(
        request: Request,
        limit: int = Query(default=50, ge=1, le=200),
        offset: int = Query(default=0, ge=0),
    ) -> dict[str, Any]:
        rows = plat(request).job_store.all()
        rows.sort(key=lambda r: r.get("created_at", ""), reverse=True)
        # Summary shape only — the full result snapshot stays behind GET /jobs/{id}.
        summaries = [
            {
                "id": r.get("id"),
                "kind": r.get("kind", ""),
                "status": r.get("status", ""),
                "project_id": r.get("project_id", ""),
                "source_id": r.get("source_id"),
                "created_at": r.get("created_at", ""),
                "completed_at": r.get("completed_at"),
                "error": r.get("error"),
            }
            for r in rows
        ]
        return _page(summaries, limit, offset)

    @app.get("/api/v1/jobs/{job_id}", tags=["jobs"])
    def get_job(job_id: str, request: Request) -> dict[str, Any]:
        row = plat(request).job_store.get(job_id)
        if row is None:
            raise _not_found("job", job_id)
        return row

    # -- retrieval --------------------------------------------------------------------
    @app.post("/api/v1/search", tags=["retrieval"])
    def search(body: SearchRequest, request: Request) -> dict[str, Any]:
        p = plat(request)
        result = p.pipeline.retrieve(body.query, project_id=body.project_id, top_k=body.top_k)
        return {
            "query": body.query,
            "project_id": body.project_id,
            "items": [item.model_dump(mode="json") for item in result.items],
        }

    # -- investigations ------------------------------------------------------------------
    @app.get("/api/v1/investigations", tags=["investigations"])
    def list_investigations(
        request: Request,
        project_id: str = "",
        limit: int = Query(default=20, ge=1, le=100),
        offset: int = Query(default=0, ge=0),
    ) -> dict[str, Any]:
        rows = [r for r in plat(request).job_store.all() if r.get("kind") == "investigation"]
        if project_id:
            rows = [r for r in rows if r.get("project_id") == project_id]
        rows.sort(key=lambda r: r.get("created_at", ""), reverse=True)
        return _page([
            {
                "id": r.get("id"),
                "question": r.get("question", ""),
                "project_id": r.get("project_id", ""),
                "status": r.get("status", ""),
                "confidence": r.get("confidence", 0.0),
                "created_at": r.get("created_at", ""),
                "trace_id": r.get("trace_id"),
            }
            for r in rows
        ], limit, offset)

    @app.post("/api/v1/investigations", tags=["investigations"])
    def run_investigation(body: InvestigationRequest, request: Request) -> dict[str, Any]:
        p = plat(request)
        trace = new_trace(name="investigation", request_id=None)
        result = p.investigate(
            body.question,
            project_id=body.project_id,
            trace=trace,
            approval_token=body.approval_token,
        )
        if result.internal_error:
            raise HTTPException(
                status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
                detail="the investigation pipeline failed internally; see server logs and the persisted trace",
            )
        return result.model_dump(mode="json")

    @app.get("/api/v1/investigations/{investigation_id}", tags=["investigations"])
    def get_investigation(investigation_id: str, request: Request) -> dict[str, Any]:
        p = plat(request)
        row = p.job_store.get(investigation_id)
        if row is None or row.get("kind") != "investigation":
            raise _not_found("investigation", investigation_id)
        if row.get("trace_id"):
            trace = p.trace_store.get(row["trace_id"])
            if trace is not None:
                row = {**row, "trace": trace.model_dump(mode="json")}
        return row

    # -- traces -----------------------------------------------------------------------------
    @app.get("/api/v1/traces", tags=["observability"])
    def list_traces(
        request: Request,
        limit: int = Query(default=20, ge=1, le=100),
        offset: int = Query(default=0, ge=0),
    ) -> dict[str, Any]:
        traces = plat(request).trace_store.recent(limit, offset=offset)
        summaries = [            {
                "trace_id": t.trace_id,
                "name": t.name,
                "status": t.status,
                "started_at": t.started_at,
                "span_count": len(t.spans),
            }
            for t in traces
        ]
        return _page(summaries, limit, offset)

    @app.get("/api/v1/traces/{trace_id}", tags=["observability"])
    def get_trace(trace_id: str, request: Request) -> dict[str, Any]:
        trace = plat(request).trace_store.get(trace_id)
        if trace is None:
            raise _not_found("trace", trace_id)
        data = trace.model_dump(mode="json")
        # Derived aggregates the dashboard wants without re-parsing spans (UX-14).
        data.update({
            "latency_ms": trace.latency_ms(),
            "tokens": trace.tokens(),
            "cost_usd": trace.cost_usd(),
            "model_calls": trace.model_calls(),
            "span_count": len(trace.spans),
        })
        return data

    # -- feedback ------------------------------------------------------------------------------
    @app.post("/api/v1/feedback", status_code=status.HTTP_201_CREATED, tags=["observability"])
    def submit_feedback(body: FeedbackRequest, request: Request) -> dict[str, Any]:
        p = plat(request)
        entry = FeedbackEntry(
            trace_id=body.trace_id,
            request_id=body.investigation_id,
            citation_id=body.citation_id,
            category=body.category,
            rating=body.rating,
            comment=body.comment,
        )
        return p.feedback_store.add(entry).model_dump(mode="json")

    @app.get("/api/v1/feedback/review", tags=["observability"])
    def review_feedback(request: Request, limit: int = 50) -> dict[str, Any]:
        """Open review queue: feedback worth promoting into the golden dataset (AI-9)."""
        from veriforge.evaluation.feedback_pool import review_pool

        return review_pool(plat(request).feedback_store, limit=max(1, min(200, limit)))

    # -- evaluations ------------------------------------------------------------------------------
    @app.post("/api/v1/evaluations/run", status_code=status.HTTP_202_ACCEPTED, tags=["evaluations"])
    def run_evaluation(body: EvaluationRunRequest, request: Request) -> dict[str, Any]:
        p = plat(request)

        def _eval() -> dict[str, Any]:
            return EvalRunner(p).run(project_id=body.project_id)

        job_id = _start_job("evaluation", {"project_id": body.project_id}, _eval)
        return {"job_id": job_id, "status": "running"}

    @app.get("/api/v1/evaluations/{run_id}", tags=["evaluations"])
    def get_evaluation(run_id: str, request: Request) -> dict[str, Any]:
        row = plat(request).evaluation_store.get(run_id)
        if row is None:
            raise _not_found("evaluation", run_id)
        return row

    # -- human approvals (spec §13.3): mint a scoped token for one pending action ----------
    @app.post("/api/v1/approvals", tags=["approvals"])
    def issue_approval(body: ApprovalIssueRequest, request: Request) -> dict[str, Any]:
        p = plat(request)
        rule = p.tool_policy.rules.get(body.tool)
        if rule is None or not rule.requires_human_approval:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                detail=f"tool '{body.tool}' does not require or allow human approval",
            )
        from veriforge.security.approval import issue_approval_token

        token, payload = issue_approval_token(
            body.tool,
            body.project_id,
            ttl_seconds=body.ttl_seconds,
            secret=p.tool_policy.approval_secret,
        )
        logger.info("approval token issued tool=%s project=%s exp=%s", body.tool, body.project_id, payload.exp)
        return {
            "token": token,
            "tool": body.tool,
            "project_id": body.project_id,
            "expires_at": datetime.fromtimestamp(payload.exp, tz=UTC).isoformat(),
        }

    # -- demo seed: bootstrap empty dashboards without leaving the UI (UX-9) ----------
    @app.post("/api/v1/seed", status_code=status.HTTP_202_ACCEPTED, tags=["projects"])
    def seed_demo(request: Request) -> dict[str, Any]:
        """Queue a golden-corpus seed job for prj_demo (idempotent)."""
        from veriforge.demo import seed_demo as _seed

        p = plat(request)

        def _do_seed() -> dict[str, Any]:
            return _seed(p)

        job_id = _start_job("demo_seed", {"project_id": "prj_demo"}, _do_seed)
        return {"job_id": job_id, "status": "running", "project_id": "prj_demo"}

    # -- error shaping: surface 422 details verbatim ---------------------------------------------
    @app.exception_handler(HTTPException)
    async def http_exception_handler(request: Request, exc: HTTPException) -> JSONResponse:
        return JSONResponse(status_code=exc.status_code, content={"error": exc.detail})

    @app.exception_handler(RequestValidationError)
    async def validation_error_handler(request: Request, exc: RequestValidationError) -> JSONResponse:
        # One human sentence, not a pydantic dump (UX-12).
        problems = []
        for err in exc.errors():
            loc = ".".join(str(x) for x in err.get("loc", []) if x != "body")
            problems.append(f"{loc or 'body'} {err.get('msg', 'invalid')}".strip())
        summary = "; ".join(problems) if problems else "the request body is invalid"
        return JSONResponse(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            content={"error": f"Request rejected: {summary}"},
        )

    # -- static dashboard (task #11 mounts web/index.html here when present) ----------------------
    try:
        from pathlib import Path

        ui_dir = Path(__file__).resolve().parents[1] / "web"
        if ui_dir.is_dir():
            from fastapi.responses import FileResponse
            from fastapi.staticfiles import StaticFiles

            app.mount("/static", StaticFiles(directory=ui_dir), name="static")

            @app.get("/", include_in_schema=False)
            def index() -> FileResponse:
                return FileResponse(ui_dir / "index.html")
    except Exception:  # noqa: BLE001 - UI is optional; the API must boot without it
        pass

    return app


def main() -> None:
    """``python -m veriforge.api.app`` — serve the API from the shared platform."""
    import uvicorn

    from veriforge.core.config import configure_logging, get_settings
    from veriforge.platform import get_platform

    configure_logging()
    settings = get_settings()
    uvicorn.run(create_app(get_platform()), host=settings.host, port=settings.port)


if __name__ == "__main__":
    main()
