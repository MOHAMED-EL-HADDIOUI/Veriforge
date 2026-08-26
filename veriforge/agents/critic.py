"""Critic agent: adversarial review; can loop back to retrieval (§7.8)."""

from __future__ import annotations

from veriforge.agents.base import BaseAgent
from veriforge.agents.context import AgentContext
from veriforge.agents.state import AgentState
from veriforge.agents.verifier import VerifierAgent


class CriticAgent(BaseAgent):
    name = "critic"

    def execute(self, state: AgentState, ctx: AgentContext) -> AgentState:
        if not state.draft:
            # Nothing to critique; abstention is decided downstream.
            state.critique_issues = ["no draft produced"]
            state.critique_passed = False
            state.log(self.name, "no draft to critique")
            return state

        data = self.call_json(
            ctx, "critique", "", "critic", state,
            draft=state.draft,
            verification=VerifierAgent.dump_verdicts(state),
        )
        issues = [i for i in data.get("issues", []) if isinstance(i, str)]
        passed = bool(data.get("pass", False)) and not issues

        # Deterministic citation check: every [cit_N] in the draft must exist
        # in the evidence set, and a supported draft needs at least one.
        import re

        cited = set(re.findall(r"\[(cit_\w+)\]", state.draft))
        known = set(state.citation_by_chunk.values())
        unknown = cited - known
        if unknown:
            issues.append(f"draft cites unknown citations: {sorted(unknown)}")
            passed = False
        if not cited:
            issues.append("draft contains no citations")
            passed = False

        state.critique_issues = issues
        state.critique_passed = passed
        state.log(self.name, f"critique {'passed' if passed else 'failed'} with {len(issues)} issue(s)")
        return state
