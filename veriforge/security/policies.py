"""Tool policy engine (spec §13.2 permission levels, §13.3 tool policy).

Every agent tool call passes through :func:`check_tool`. Write-capable tools
are disabled by default and require an explicit human approval token.
"""

from __future__ import annotations

import threading
from dataclasses import dataclass, field
from typing import Literal

from veriforge.security.approval import (
    DEFAULT_APPROVAL_SECRET,
    ApprovalTokenError,
    verify_approval_token,
)

PermissionLevel = Literal[
    "public_reader",
    "project_reader",
    "analyst",
    "evaluator",
    "maintainer",
    "action_approver",
    "administrator",
]

# Ordered least -> most privileged; a level implies all lower levels.
_LEVEL_ORDER: list[PermissionLevel] = [
    "public_reader",
    "project_reader",
    "analyst",
    "evaluator",
    "maintainer",
    "action_approver",
    "administrator",
]


@dataclass
class ToolRule:
    name: str
    enabled: bool = True
    mode: Literal["read_only", "write"] = "read_only"
    requires_human_approval: bool = False
    sandbox_required: bool = False
    min_permission: PermissionLevel = "project_reader"


def _default_rules() -> dict[str, ToolRule]:
    rules = [
        ToolRule("document_search"),
        ToolRule("graph_search"),
        ToolRule("issue_search"),
        ToolRule("repository_search"),
        ToolRule("repository_write", enabled=False, mode="write", requires_human_approval=True, sandbox_required=True),
        ToolRule("shell_execution", enabled=False, mode="write", sandbox_required=True),
        ToolRule("deployment_action", enabled=False, mode="write", requires_human_approval=True, min_permission="action_approver"),
        ToolRule("payment_action", enabled=False, mode="write", requires_human_approval=True, min_permission="action_approver"),
    ]
    return {r.name: r for r in rules}


@dataclass
class ToolPolicy:
    """Allowlist-based tool governance with cryptographic approval tokens.

    A token is only honored when it is signed by ``approval_secret``, scoped
    to the exact tool (and project), unexpired, and not previously consumed.
    A valid token implies the human approver's ``action_approver`` level for
    this one decision — that is what makes the deployment/payment rules
    reachable at all. Consumption is process-local (single-use).
    """

    rules: dict[str, ToolRule] = field(default_factory=_default_rules)
    approval_secret: str = DEFAULT_APPROVAL_SECRET
    _consumed_jtis: set[str] = field(default_factory=set, init=False, repr=False)
    _lock: threading.Lock = field(default_factory=threading.Lock, init=False, repr=False)

    def set_rule(self, rule: ToolRule) -> None:
        self.rules[rule.name] = rule

    def evaluate(
        self,
        tool: str,
        caller_level: PermissionLevel = "project_reader",
        approval_token: str | None = None,
        project_id: str | None = None,
    ) -> PolicyDecision:
        rule = self.rules.get(tool)
        if rule is None:
            return PolicyDecision(allowed=False, reason=f"tool not in allowlist: {tool}")
        if not rule.enabled:
            return PolicyDecision(allowed=False, reason=f"tool disabled by policy: {tool}")

        effective_level = caller_level
        if rule.requires_human_approval:
            if not approval_token:
                return PolicyDecision(
                    allowed=False,
                    reason="human approval required",
                    needs_approval=True,
                )
            try:
                payload = verify_approval_token(
                    approval_token, tool, project_id or "", secret=self.approval_secret
                )
            except ApprovalTokenError as exc:
                return PolicyDecision(allowed=False, reason=f"approval rejected: {exc}")
            with self._lock:
                if payload.jti in self._consumed_jtis:
                    return PolicyDecision(allowed=False, reason="approval token already used")
                self._consumed_jtis.add(payload.jti)
            effective_level = "action_approver"

        if _LEVEL_ORDER.index(effective_level) < _LEVEL_ORDER.index(rule.min_permission):
            return PolicyDecision(allowed=False, reason=f"requires permission level {rule.min_permission}")
        return PolicyDecision(allowed=True, reason="ok", needs_approval=False, rule=rule)


@dataclass
class PolicyDecision:
    allowed: bool
    reason: str
    needs_approval: bool = False
    rule: ToolRule | None = None


def check_tool(
    policy: ToolPolicy,
    tool: str,
    caller_level: PermissionLevel = "project_reader",
    approval_token: str | None = None,
    project_id: str | None = None,
) -> PolicyDecision:
    return policy.evaluate(tool, caller_level, approval_token, project_id=project_id)
