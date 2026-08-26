"""Action agent: execute only human-approved, policy-allowed actions (§13.3).

By default this agent records the proposal and stops — execution happens
only after an approval token is supplied and the tool policy allows it.
Sandboxed execution backends plug in via the ``executor`` callable.
"""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

from veriforge.agents.base import BaseAgent
from veriforge.agents.context import AgentContext
from veriforge.agents.state import AgentState

Executor = Callable[[str, dict[str, Any]], dict[str, Any]]


class ActionAgent(BaseAgent):
    name = "action_agent"

    def __init__(self, executor: Executor | None = None) -> None:
        self.executor = executor

    def execute(self, state: AgentState, ctx: AgentContext) -> AgentState:
        action = state.pending_action
        if action is None:
            return state

        approval_token = ctx.extra.get("approval_token")
        decision = ctx.tool_policy.evaluate(
            action.tool, approval_token=approval_token, project_id=state.project_id
        )

        if not decision.allowed:
            if decision.needs_approval:
                state.status = "REQUIRES_APPROVAL"
                state.log(self.name, f"action '{action.tool}' held: {decision.reason}")
            else:
                state.log(self.name, f"action '{action.tool}' denied by policy: {decision.reason}")
                action.policy_decision = "deny"
            return state

        # Approved + enabled: execute through the sandboxed executor if one exists.
        if self.executor is None:
            state.log(self.name, "no executor configured; action approved but not executed")
            return state

        result = self.executor(action.tool, action.parameters)
        state.log(self.name, f"executed '{action.tool}': {result.get('status', 'ok')}", result=result)
        ctx.extra["action_result"] = result
        return state
