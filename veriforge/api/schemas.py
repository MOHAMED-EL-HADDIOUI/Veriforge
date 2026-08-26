"""Request models for the API gateway.

Responses reuse the platform's own serializable types (InvestigationResult,
IngestReport) — the API never re-shapes the evidence chain, so what the UI
renders is exactly what the pipeline produced (spec §7.2).
"""

from __future__ import annotations

from typing import Any

from pydantic import BaseModel, Field

from veriforge.observability.feedback import FeedbackCategory


class ProjectCreate(BaseModel):
    name: str = Field(min_length=1, max_length=120)
    description: str = ""


class SourceCreate(BaseModel):
    project_id: str = Field(min_length=1)
    name: str = Field(min_length=1, max_length=120)
    kind: str = Field(
        description="file | url | openapi | github_repository | github_issue | github_pull_request",
    )
    config: dict[str, Any] = Field(default_factory=dict)


class SourceSync(BaseModel):
    project_id: str | None = Field(default=None, description="Override the source's project when set")


class SearchRequest(BaseModel):
    query: str = Field(min_length=1, max_length=2000)
    project_id: str = Field(min_length=1, description="Projects are tenant boundaries; empty is rejected")
    top_k: int = Field(default=5, ge=1, le=20)


class InvestigationRequest(BaseModel):
    question: str = Field(min_length=1, max_length=4000)
    project_id: str = Field(min_length=1, description="Projects are tenant boundaries; empty is rejected")
    approval_token: str | None = None


class ApprovalIssueRequest(BaseModel):
    tool: str = Field(min_length=1)
    project_id: str = ""
    ttl_seconds: int = Field(default=600, ge=10, le=3600)


class FeedbackRequest(BaseModel):
    trace_id: str | None = None
    investigation_id: str | None = None
    citation_id: str | None = None
    category: FeedbackCategory
    rating: int | None = Field(default=None, ge=1, le=5)
    comment: str | None = Field(default=None, max_length=4000)


class EvaluationRunRequest(BaseModel):
    project_id: str = "prj_eval"


class HealthResponse(BaseModel):
    status: str = "ok"
    version: str
    projects: int
    documents: int
    chunks: int
