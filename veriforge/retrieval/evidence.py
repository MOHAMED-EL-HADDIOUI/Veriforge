"""Evidence models shared by retrieval and agents (spec §7.8 EvidenceItem)."""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

from pydantic import BaseModel, Field

if TYPE_CHECKING:
    from veriforge.core.schema import Chunk


class EvidenceItem(BaseModel):
    chunk_id: str
    text: str
    source_uri: str = ""
    document_id: str = ""
    project_id: str = ""
    section_path: list[str] = Field(default_factory=list)
    version: str | None = None
    updated_at: str | None = None
    relevance_score: float = 0.0
    semantic_score: float = 0.0
    keyword_score: float = 0.0
    reranker_score: float = 0.0
    freshness_score: float = 1.0
    authority_score: float = 0.5
    agreement_score: float = 0.0
    final_score: float = 0.0
    supports_claims: list[str] = Field(default_factory=list)
    injection_verdict: str = "clean"
    metadata: dict[str, Any] = Field(default_factory=dict)


class EvidenceSet(BaseModel):
    """The ranked evidence returned by the retrieval pipeline."""

    query: str
    items: list[EvidenceItem] = Field(default_factory=list)
    mode: str = "hybrid"
    contradictions_detected: int = 0

    def top(self, k: int) -> list[EvidenceItem]:
        return self.items[:k]

    @property
    def best_score(self) -> float:
        return self.items[0].final_score if self.items else 0.0


def evidence_from_chunk(chunk: Chunk, **scores: float) -> EvidenceItem:
    """Convert an indexed chunk into an evidence item with score slots."""
    return EvidenceItem(
        chunk_id=chunk.chunk_id,
        text=chunk.text,
        source_uri=chunk.source_uri,
        document_id=chunk.document_id,
        project_id=chunk.project_id,
        section_path=chunk.section_path,
        version=chunk.version,
        updated_at=chunk.updated_at.isoformat() if chunk.updated_at else None,
        metadata=chunk.metadata,
        **scores,
    )
