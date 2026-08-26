"""Graph data model (spec §7.6 entity and relationship types)."""

from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, Field

from veriforge.core.ids import new_id

ENTITY_TYPES = (
    "Service",
    "Repository",
    "Module",
    "Function",
    "ApiEndpoint",
    "DataModel",
    "Database",
    "Dependency",
    "Deployment",
    "Incident",
    "Issue",
    "PullRequest",
    "Team",
    "Person",
    "Version",
    "ConfigurationKey",
    "SecurityControl",
)

RELATIONSHIP_TYPES = (
    "DEPENDS_ON",
    "CALLS",
    "IMPLEMENTS",
    "DEPLOYED_BY",
    "AFFECTED_BY",
    "FIXED_BY",
    "DEPRECATED_IN",
    "REPLACED_BY",
    "DOCUMENTED_IN",
    "CONTRADICTS",
    "OWNED_BY",
    "CHANGED_IN",
    "USES",
    "STORES_DATA_IN",
)

EntityType = Literal[
    "Service", "Repository", "Module", "Function", "ApiEndpoint", "DataModel",
    "Database", "Dependency", "Deployment", "Incident", "Issue", "PullRequest",
    "Team", "Person", "Version", "ConfigurationKey", "SecurityControl",
]

RelationshipType = Literal[
    "DEPENDS_ON", "CALLS", "IMPLEMENTS", "DEPLOYED_BY", "AFFECTED_BY",
    "FIXED_BY", "DEPRECATED_IN", "REPLACED_BY", "DOCUMENTED_IN", "CONTRADICTS",
    "OWNED_BY", "CHANGED_IN", "USES", "STORES_DATA_IN",
]


class Entity(BaseModel):
    id: str = Field(default_factory=lambda: new_id("ent"))
    project_id: str
    type: str
    name: str
    # Provenance: every entity must trace back to a source chunk/document.
    source_chunk_id: str | None = None
    source_document_id: str | None = None
    source_uri: str | None = None
    attributes: dict[str, Any] = Field(default_factory=dict)


class Relationship(BaseModel):
    id: str = Field(default_factory=lambda: new_id("rel"))
    project_id: str
    subject_id: str
    predicate: str
    object_id: str
    # Provenance is mandatory: a relationship without a source reference is
    # never treated as authoritative (spec §7.6).
    provenance: dict[str, Any] = Field(default_factory=dict)
    attributes: dict[str, Any] = Field(default_factory=dict)
