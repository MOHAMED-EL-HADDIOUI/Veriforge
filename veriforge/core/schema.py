"""Canonical document and chunk schemas (spec §7.3 / §7.4)."""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any, Literal

from pydantic import BaseModel, Field

SourceType = Literal[
    "file",
    "url",
    "github_repository",
    "github_issue",
    "github_pull_request",
    "openapi",
    "pdf",
    "text",
]


class SourceLocation(BaseModel):
    source_type: SourceType
    uri: str
    repository: str | None = None
    commit_sha: str | None = None
    branch: str | None = None
    page_number: int | None = None
    line_start: int | None = None
    line_end: int | None = None


def utcnow() -> datetime:
    return datetime.now(UTC)


class CanonicalDocument(BaseModel):
    document_id: str
    project_id: str
    source_id: str | None = None
    title: str
    content: str = ""
    mime_type: str = "text/plain"
    language: str | None = None
    source: SourceLocation
    version: str | None = None
    content_hash: str = ""
    created_at: datetime | None = None
    updated_at: datetime | None = None
    ingested_at: datetime = Field(default_factory=utcnow)
    access_scope: str = "project"
    metadata: dict[str, Any] = Field(default_factory=dict)


class Chunk(BaseModel):
    chunk_id: str
    document_id: str
    project_id: str
    text: str
    section_path: list[str] = Field(default_factory=list)
    source_uri: str = ""
    commit_sha: str | None = None
    line_start: int | None = None
    line_end: int | None = None
    page_number: int | None = None
    version: str | None = None
    created_at: datetime | None = None
    updated_at: datetime | None = None
    access_scope: str = "project"
    # Parent-child chunking (§7.5): focused chunk points at a larger parent.
    parent_chunk_id: str | None = None
    # Persisted embedding: avoids re-embedding the whole corpus on startup.
    # Absent or dimension-mismatched vectors are transparently recomputed.
    vector: list[float] | None = None
    embedding_model: str | None = None
    metadata: dict[str, Any] = Field(default_factory=dict)
