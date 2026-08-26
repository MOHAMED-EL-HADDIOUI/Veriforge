"""Planner agent: research plan + retrieval subqueries (spec §7.8)."""

from __future__ import annotations

from veriforge.agents.base import BaseAgent
from veriforge.agents.context import AgentContext
from veriforge.agents.state import AgentState


class PlannerAgent(BaseAgent):
    name = "planner"

    def execute(self, state: AgentState, ctx: AgentContext) -> AgentState:
        data = self.call_json(
            ctx, "plan", "", "planner", state,
            question=state.question,
            classification=state.question_type,
            max_model_calls=ctx.settings.budget.max_model_calls,
        )
        plan = data.get("plan", [])
        subqueries = data.get("subqueries", [])
        state.plan = [s for s in plan if isinstance(s, str)][:8]
        state.subqueries = [q for q in subqueries if isinstance(q, str) and q.strip()][:5]
        if state.question not in state.subqueries:
            state.subqueries.insert(0, state.question)
        state.log(self.name, f"plan with {len(state.plan)} steps, {len(state.subqueries)} subqueries")
        return state
