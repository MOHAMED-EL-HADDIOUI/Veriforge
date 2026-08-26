"""Agent state shared across the investigation pipeline (spec §7.8)."""

from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, Field

from veriforge.core.ids import new_id
from veriforge.core.schema import utcnow
from veriforge.graph.contradictions import Contradiction
from veriforge.retrieval.evidence import EvidenceSet

AnswerStatus = Literal[
    "IN_PROGRESS",
    "SUPPORTED",
    "PARTIALLY_SUPPORTED",
    "CONTRADICTED",
    "INSUFFICIENT_EVIDENCE",
    "REQUIRES_APPROVAL",
]

FINAL_STATUSES = (
    "SUPPORTED",
    "PARTIALLY_SUPPORTED",
    "CONTRADICTED",
    "INSUFFICIENT_EVIDENCE",
    "REQUIRES_APPROVAL",
)


class Citation(BaseModel):
    """A citable reference to a source chunk (spec §7.11)."""

    id: str
    chunk_id: str
    source_uri: str = ""
    document_id: str = ""
    section_path: list[str] = Field(default_factory=list)
    version: str | None = None
    updated_at: str | None = None
    excerpt: str = ""


class PendingAction(BaseModel):
    """A proposed side-effecting action awaiting human approval."""

    tool: str
    description: str
    parameters: dict[str, Any] = Field(default_factory=dict)
    risk_level: str = "medium"
    policy_decision: str = ""  # allow | require_approval | deny
    reason: str = ""


class AgentState(BaseModel):
    """Mutable state threaded through every agent in the workflow."""

    investigation_id: str = Field(default_factory=lambda: new_id("inv"))
    project_id: str = ""
    question: str
    created_at: str = Field(default_factory=utcnow)

    # Intake
    question_type: str = "factual_question"
    risk_level: str = "low"
    pii_redacted: bool = False

    # Planning
    plan: list[str] = Field(default_factory=list)
    subqueries: list[str] = Field(default_factory=list)
    filters: dict[str, Any] = Field(default_factory=dict)

    # Retrieval
    evidence: EvidenceSet | None = None
    citations: list[Citation] = Field(default_factory=list)
    citation_by_chunk: dict[str, str] = Field(default_factory=dict)

    # Research / verification
    draft: str = ""
    claims: list[dict[str, Any]] = Field(default_factory=list)
    verdicts: list[dict[str, Any]] = Field(default_factory=list)
    support_ratio: float = 0.0
    contradictions: list[Contradiction] = Field(default_factory=list)
    critique_issues: list[str] = Field(default_factory=list)
    critique_passed: bool = False

    # Outcome
    answer: str = ""
    status: AnswerStatus = "IN_PROGRESS"
    confidence: float = 0.0
    abstention_reason: str | None = None
    iterations: int = 0
    max_iterations: int = 2
    requires_action: bool = False
    pending_action: PendingAction | None = None

    # Diagnostics
    error: str | None = None
    events: list[dict[str, Any]] = Field(default_factory=list)

    def log(self, agent: str, message: str, **extra: Any) -> None:
        entry = {"at": utcnow(), "agent": agent, "message": message}
        entry.update(extra)
        self.events.append(entry)

    def citation_for(self, chunk_id: str) -> str:
        """Stable citation id for a chunk (deterministic per chunk)."""
        from veriforge.core.ids import content_id

        cit = self.citation_by_chunk.get(chunk_id)
        if cit is None:
            cit = content_id("cit", chunk_id)
            self.citation_by_chunk[chunk_id] = cit
        return cit

    @property
    def is_final(self) -> bool:
        return self.status in FINAL_STATUSES
