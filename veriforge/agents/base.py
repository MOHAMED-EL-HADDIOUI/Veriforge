"""Base agent: traced run + structured JSON helpers."""

from __future__ import annotations

import json
from typing import Any

from veriforge.agents.context import AgentContext
from veriforge.agents.state import AgentState
from veriforge.model_gateway.routing import route_task
from veriforge.retrieval.evidence import EvidenceSet


class BaseAgent:
    name = "base"

    def run(self, state: AgentState, ctx: AgentContext) -> AgentState:
        if ctx.trace is not None:
            with ctx.trace.span(f"agent.{self.name}"):
                return self.execute(state, ctx)
        return self.execute(state, ctx)

    def execute(self, state: AgentState, ctx: AgentContext) -> AgentState:  # pragma: no cover
        raise NotImplementedError

    # -- helpers ---------------------------------------------------------------
    def call_json(self, ctx: AgentContext, task: str, prompt: str, template: str, state: AgentState, **fields: Any) -> dict:
        """Render a prompt template and call the gateway expecting JSON.

        On unparseable output we make exactly one bounded retry (transient
        provider glitches corrupt JSON more often than the task itself is
        broken). Only after both attempts fail do we return {} and log it —
        never silently on the first attempt (AI-4).

        AI-8: the prompt version actually rendered (``<name>-v<N>``) rides on
        every model span so a regression can be blamed to the prompt revision.
        """
        rendered = ctx.registry.render(template, **fields)
        model_class = route_task(task)
        template_obj = ctx.registry.get(template)
        prompt_ref = template_obj.ref if template_obj is not None else template

        def _attempt(retry: bool = False) -> dict | None:
            attributes = {"agent": self.name, "prompt": prompt_ref}
            if retry:
                attributes["retry"] = "json_repair"
            result = ctx.gateway.call(
                task, rendered,
                model_class=model_class,
                expect_json=True,
                trace=ctx.trace,
                attributes=attributes,
                budget_state=ctx.extra.get("budget"),
            )
            structured = result.structured if isinstance(result.structured, dict) else None
            if structured and "raw" not in structured:
                return structured
            try:
                data = json.loads(result.text)
                return data if isinstance(data, dict) else None
            except (ValueError, TypeError):
                return None

        data = _attempt()
        if data is None:
            state.log(self.name, f"unparseable JSON from task {task}; retrying once")
            data = _attempt(retry=True)
            if data is None:
                state.log(self.name, f"task {task} still returned unparseable JSON after retry")
                return {}
        return data

    @staticmethod
    def format_evidence(evidence: EvidenceSet, state: AgentState, top_k: int = 8) -> str:
        """Render evidence items as [cit_x] blocks the mock/LLM protocol parses."""
        blocks = []
        for item in evidence.top(top_k):
            cit = state.citation_for(item.chunk_id)
            blocks.append(f"[{cit}]\n{item.text}")
        return "\n---\n".join(blocks)
