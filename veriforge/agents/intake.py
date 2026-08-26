"""Intake agent: PII redaction, question classification, action detection."""

from __future__ import annotations

import re

from veriforge.agents.base import BaseAgent
from veriforge.agents.context import AgentContext
from veriforge.agents.state import AgentState, PendingAction
from veriforge.retrieval.rewriting import classify_question
from veriforge.security.pii import redact_pii
from veriforge.security.secrets import redact_secrets

# Question shapes that request a side-effecting action rather than an answer.
_ACTION_PATTERNS: list[tuple[str, str, re.Pattern[str]]] = [
    ("deployment_action", "Deploy the fix", re.compile(r"\bdeploy\b.*\b(fix|change|patch|release)\b|\b(fix|patch)\b.*\bdeploy\b", re.I)),
    ("deployment_action", "Deploy a service", re.compile(r"\bdeploy\b.*\b(production|staging|prod)\b|\bdeploy\b.*\b(service|application|app|version|build)\b", re.I)),
    ("repository_write", "Open a pull request", re.compile(r"\b(open|create|file)\b.*\b(pull request|pr|issue)\b", re.I)),
    ("repository_write", "Merge the change", re.compile(r"\bmerge\b.*\b(branch|pr|pull request|change)\b", re.I)),
    ("shell_execution", "Run the migration script", re.compile(r"\brun\b.*\b(migration|script)\b|\bexecute\b.*\bscript\b", re.I)),
    ("payment_action", "Refund the payment", re.compile(r"\b(refund|cancel|void)\b.*\b(order|payment|charge|transaction)\b", re.I)),
]


class IntakeAgent(BaseAgent):
    name = "intake"

    def execute(self, state: AgentState, ctx: AgentContext) -> AgentState:
        if ctx.settings.security.pii_redaction:
            cleaned, report = redact_pii(state.question)
            cleaned, _ = redact_secrets(cleaned)
            if cleaned != state.question:
                state.question = cleaned
                state.pii_redacted = True
                state.log(self.name, f"redacted {len(report.findings)} PII findings from question")

        result = classify_question(ctx.gateway, ctx.registry, state.question, trace=ctx.trace)
        state.question_type = result["question_type"]
        state.risk_level = result["risk_level"]
        state.log(self.name, f"classified as {state.question_type} (risk={state.risk_level})")

        # Detect action requests: VeriForge proposes, never executes.
        for tool, description, pattern in _ACTION_PATTERNS:
            match = pattern.search(state.question)
            if match:
                decision = ctx.tool_policy.evaluate(tool)
                state.requires_action = True
                state.pending_action = PendingAction(
                    tool=tool,
                    description=f"{description}: {match.group(0).strip()}",
                    risk_level=state.risk_level,
                    policy_decision="require_approval" if decision.needs_approval else ("deny" if not decision.allowed else "allow"),
                    reason=decision.reason,
                )
                state.log(self.name, f"action requested ({tool}) — routed to approval gate: {decision.reason}")
                break

        return state
