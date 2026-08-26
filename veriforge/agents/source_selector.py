"""Source selector: choose which source classes to query (spec §7.8).

Deterministic routing from question type to source-type filters; a learned
selector can replace this behind the same interface.
"""

from __future__ import annotations

from veriforge.agents.base import BaseAgent
from veriforge.agents.context import AgentContext
from veriforge.agents.state import AgentState

# Question type -> preferred source classes (empty = all sources).
SOURCE_ROUTING: dict[str, list[str]] = {
    "incident_investigation": ["github_issue", "github_pull_request", "file", "text", "url"],
    "api_migration": ["openapi", "file", "github_repository", "url"],
    "impact_analysis": ["github_repository", "openapi", "file"],
    "architecture_review": ["file", "pdf", "url", "github_repository"],
    "repository_onboarding": ["github_repository", "file", "url"],
    "implementation_plan": ["file", "openapi", "url"],
    "factual_question": [],
}


class SourceSelectorAgent(BaseAgent):
    name = "source_selector"

    def execute(self, state: AgentState, ctx: AgentContext) -> AgentState:
        preferred = SOURCE_ROUTING.get(state.question_type, [])
        if preferred:
            # Prefer, but never hard-exclude: retrieval treats this as a boost
            # list rather than a filter so rare-but-critical sources survive.
            state.filters["preferred_source_types"] = preferred
        state.log(self.name, f"source routing for {state.question_type}: {preferred or 'all sources'}")
        return state
