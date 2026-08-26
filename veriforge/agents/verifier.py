"""Verifier agent: check every extracted claim against the evidence (§7.9)."""

from __future__ import annotations

import json

from veriforge.agents.base import BaseAgent
from veriforge.agents.context import AgentContext
from veriforge.agents.state import AgentState


class VerifierAgent(BaseAgent):
    name = "verifier"

    def execute(self, state: AgentState, ctx: AgentContext) -> AgentState:
        if not state.claims:
            state.verdicts = []
            state.support_ratio = 0.0
            state.log(self.name, "no claims to verify")
            return state

        claims_block = "\n".join(
            f"C{i + 1}: {claim['claim']}" for i, claim in enumerate(state.claims)
        )
        evidence_block = self.format_evidence(state.evidence, state) if state.evidence else ""
        data = self.call_json(
            ctx, "verify", "", "verifier", state,
            claims=claims_block, evidence=evidence_block,
        )
        verdicts = data.get("verdicts", [])
        state.verdicts = [v for v in verdicts if isinstance(v, dict) and v.get("claim_id")]

        # Map verdicts back onto claims and citations.
        supported = 0
        for verdict in state.verdicts:
            if verdict.get("supported"):
                supported += 1
        state.support_ratio = round(supported / max(1, len(state.verdicts)), 3)
        state.log(self.name, f"{supported}/{len(state.verdicts)} claims supported")
        return state

    @staticmethod
    def dump_verdicts(state: AgentState) -> str:
        return json.dumps(state.verdicts, ensure_ascii=False)
