"""Researcher agent: claim extraction + cited draft synthesis."""

from __future__ import annotations

from veriforge.agents.base import BaseAgent
from veriforge.agents.context import AgentContext
from veriforge.agents.state import AgentState


class ResearcherAgent(BaseAgent):
    name = "researcher"

    def execute(self, state: AgentState, ctx: AgentContext) -> AgentState:
        if not state.evidence or not state.evidence.items:
            state.log(self.name, "no evidence to synthesize")
            return state

        evidence_block = self.format_evidence(state.evidence, state)

        # 1. Extract verifiable claims (each tied to citations).
        claims_data = self.call_json(
            ctx, "extract_claims", "", "extractor", state,
            question=state.question, evidence=evidence_block,
        )
        claims = claims_data.get("claims", [])
        state.claims = []
        for i, c in enumerate(claims):
            if isinstance(c, dict) and c.get("claim"):
                c["claim_id"] = f"C{i + 1}"
                state.claims.append(c)

        # 2. Synthesize a cited draft answer.
        draft_data = self.call_json(
            ctx, "draft", "", "researcher", state,
            question=state.question, evidence=evidence_block,
        )
        state.draft = (draft_data.get("draft") or "").strip()
        cited = draft_data.get("citations", [])
        known = set(state.citation_by_chunk.values())
        # Drop citations the model invented that are not in the evidence set.
        invalid = [c for c in cited if c not in known]
        if invalid:
            for cit in invalid:
                state.draft = state.draft.replace(f"[{cit}]", "")
            state.log(self.name, f"removed {len(invalid)} hallucinated citations: {invalid}")
        state.log(
            self.name,
            f"{len(state.claims)} claims extracted; draft {len(state.draft)} chars; "
            f"{len([c for c in cited if c in known])}/{len(cited)} citations valid",
        )
        return state
