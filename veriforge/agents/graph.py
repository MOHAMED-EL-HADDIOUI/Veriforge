"""Investigation result + the agent workflow graph (spec §7.8).

The graph encodes the state machine:

    intake -> planner -> source_selector -> retriever -> researcher
           -> contradiction_analyst -> verifier -> critic -> report_writer
    critic -fail-> retriever   (bounded loop, max_iterations)
    report_writer (action requested) -> action_agent

Budget exhaustion and retrieval errors short-circuit to an honest
INSUFFICIENT_EVIDENCE result — the platform never fails silently.
"""

from __future__ import annotations

import logging
import time
from typing import Any

from pydantic import BaseModel, Field

from veriforge.agents.action_agent import ActionAgent
from veriforge.agents.context import AgentContext
from veriforge.agents.contradiction_analyst import ContradictionAnalystAgent
from veriforge.agents.critic import CriticAgent
from veriforge.agents.intake import IntakeAgent
from veriforge.agents.planner import PlannerAgent
from veriforge.agents.report_writer import ReportWriterAgent
from veriforge.agents.researcher import ResearcherAgent
from veriforge.agents.retriever import RetrieverAgent
from veriforge.agents.source_selector import SourceSelectorAgent
from veriforge.agents.state import AgentState, Citation
from veriforge.agents.verifier import VerifierAgent
from veriforge.model_gateway.base import BudgetExceededError


def _excerpt(text: str, limit: int = 280) -> str:
    """A provenance-safe prefix of the chunk text for citation excerpts.

    Cutting at a fixed character position can split mid-token or mid-PII so
    the redacted excerpt no longer substring-matches the stored chunk. Break
    on the last whitespace boundary inside the limit instead (AI-1).
    """
    if len(text) <= limit:
        return text
    cut = text[:limit]
    return cut[: cut.rfind(" ")] if " " in cut else cut


class InvestigationResult(BaseModel):
    """Final, serializable outcome of one investigation (spec §7.2 API)."""

    investigation_id: str
    project_id: str = ""
    question: str
    answer: str = ""
    status: str
    confidence: float = 0.0
    abstention_reason: str | None = None
    citations: list[Citation] = Field(default_factory=list)
    evidence_chunk_ids: list[str] = Field(default_factory=list)
    contradictions: list[dict[str, Any]] = Field(default_factory=list)
    claims: list[dict[str, Any]] = Field(default_factory=list)
    verdicts: list[dict[str, Any]] = Field(default_factory=list)
    plan: list[str] = Field(default_factory=list)
    question_type: str = "factual_question"
    risk_level: str = "low"
    pii_redacted: bool = False
    iterations: int = 0
    events: list[dict[str, Any]] = Field(default_factory=list)
    latency_ms: float = 0.0
    requires_approval: bool = False
    pending_action: dict[str, Any] | None = None
    trace_id: str | None = None
    internal_error: bool = False

    @classmethod
    def from_state(
        cls,
        state: AgentState,
        latency_ms: float,
        trace_id: str | None = None,
        internal_error: bool = False,
    ) -> InvestigationResult:
        citations: dict[str, Citation] = {}
        for item in (state.evidence.items if state.evidence else []):
            cit_id = state.citation_by_chunk.get(item.chunk_id)
            if cit_id and cit_id not in citations:
                citations[cit_id] = Citation(
                    id=cit_id,
                    chunk_id=item.chunk_id,
                    source_uri=item.source_uri,
                    document_id=item.document_id,
                    section_path=item.section_path,
                    version=item.version,
                    updated_at=item.updated_at,
                    excerpt=_excerpt(item.text),
                )
        return cls(
            investigation_id=state.investigation_id,
            project_id=state.project_id,
            question=state.question,
            answer=state.answer,
            status=state.status,
            confidence=state.confidence,
            abstention_reason=state.abstention_reason,
            citations=list(citations.values()),
            evidence_chunk_ids=[i.chunk_id for i in (state.evidence.items if state.evidence else [])],
            contradictions=[c.model_dump(mode="json") for c in state.contradictions],
            claims=state.claims,
            verdicts=state.verdicts,
            plan=state.plan,
            question_type=state.question_type,
            risk_level=state.risk_level,
            pii_redacted=state.pii_redacted,
            iterations=state.iterations,
            events=state.events,
            latency_ms=round(latency_ms, 1),
            requires_approval=state.requires_action,
            pending_action=state.pending_action.model_dump() if state.pending_action else None,
            trace_id=trace_id,
            internal_error=internal_error,
        )


class InvestigationGraph:
    """Runs the agent state machine over an AgentState."""

    logger = logging.getLogger("veriforge.agents.graph")

    def __init__(self, action_executor: Any = None) -> None:
        self.intake = IntakeAgent()
        self.planner = PlannerAgent()
        self.source_selector = SourceSelectorAgent()
        self.retriever = RetrieverAgent()
        self.researcher = ResearcherAgent()
        self.contradiction_analyst = ContradictionAnalystAgent()
        self.verifier = VerifierAgent()
        self.critic = CriticAgent()
        self.report_writer = ReportWriterAgent()
        self.action_agent = ActionAgent(executor=action_executor)

    def run(self, state: AgentState, ctx: AgentContext) -> AgentState:
        started = time.monotonic()
        try:
            self.intake.run(state, ctx)
            self.planner.run(state, ctx)
            self.source_selector.run(state, ctx)
            state = self._verification_loop(state, ctx)
            if state.requires_action and state.status != "INSUFFICIENT_EVIDENCE":
                self.action_agent.run(state, ctx)
        except BudgetExceededError as exc:
            state.status = "INSUFFICIENT_EVIDENCE"
            state.abstention_reason = f"Request budget exceeded ({exc}); aborting safely."
            state.answer = (
                "The investigation exceeded its token/call budget before reaching a "
                "verified answer. VeriForge abstains rather than returning a partial result."
            )
            state.log("graph", f"budget exceeded: {exc}")
        except Exception as exc:  # noqa: BLE001 — top-level guard, must never crash the API
            # A genuine bug is not thin evidence: log it loudly and flag the
            # state so the API layer can return a 5xx instead of a fake
            # abstention (clients must be able to tell them apart).
            self.logger.exception("investigation %s failed with an internal error", state.investigation_id)
            state.status = "INSUFFICIENT_EVIDENCE"
            state.error = repr(exc)
            ctx.extra["internal_error"] = repr(exc)
            state.abstention_reason = f"Investigation error: {exc!r}"
            state.log("graph", f"error: {exc!r}")

        elapsed_ms = (time.monotonic() - started) * 1000
        if ctx.trace is not None:
            ctx.trace.finish(status="completed" if state.is_final else "error", investigation=state.investigation_id)
        ctx.extra["latency_ms"] = elapsed_ms
        return state

    def _verification_loop(self, state: AgentState, ctx: AgentContext) -> AgentState:
        """retrieve -> research -> contradictions -> verify -> critique (-> loop)."""
        while True:
            self.retriever.run(state, ctx)
            self.researcher.run(state, ctx)
            self.contradiction_analyst.run(state, ctx)
            self.verifier.run(state, ctx)
            self.critic.run(state, ctx)

            if state.critique_passed:
                break
            if state.iterations >= state.max_iterations:
                state.log("graph", f"critique still failing after {state.iterations} iteration(s); finalizing anyway")
                break
            state.log("graph", "critic requested re-retrieval; looping back")

        self.report_writer.run(state, ctx)
        return state
