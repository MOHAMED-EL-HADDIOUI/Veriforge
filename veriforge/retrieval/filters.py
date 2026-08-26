"""Shared chunk-filter predicate for dense, keyword and fused retrieval.

One implementation so every retrieval mode applies identical tenant/version
semantics (a previous duplication had already drifted between modes).
"""

from __future__ import annotations

from typing import Any

from veriforge.core.schema import Chunk


def chunk_repository(chunk: Chunk) -> str | None:
    """The repository a chunk belongs to, from metadata or its source URI."""
    repo = chunk.metadata.get("repository")
    if repo:
        return repo
    if "://" in chunk.source_uri:
        return chunk.source_uri.split("://")[-1].split("/")[0] or None
    return None


def matches_filters(chunk: Chunk, filters: dict[str, Any]) -> bool:
    if "project_id" in filters and chunk.project_id != filters["project_id"]:
        return False
    if "document_id" in filters and chunk.document_id != filters["document_id"]:
        return False
    if "versions" in filters and chunk.version not in filters["versions"]:
        return False
    if "repositories" in filters and chunk_repository(chunk) not in filters["repositories"]:
        return False
    if "source_types" in filters and chunk.metadata.get("source_type") not in filters["source_types"]:
        return False
    if "access_scope" in filters and chunk.access_scope != filters["access_scope"]:
        return False
    return True
