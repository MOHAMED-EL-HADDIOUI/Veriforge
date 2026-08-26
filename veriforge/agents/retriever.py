"""Retriever agent: run the retrieval pipeline over the plan's subqueries."""

from __future__ import annotations

from veriforge.agents.base import BaseAgent
from veriforge.agents.context import AgentContext
from veriforge.agents.state import AgentState
from veriforge.retrieval.evidence import EvidenceSet


class RetrieverAgent(BaseAgent):
    name = "retriever"

    def execute(self, state: AgentState, ctx: AgentContext) -> AgentState:
        budget = ctx.settings.budget
        queries = list(state.subqueries or [state.question])
        # Hard filter only; preferred sources are handled as boosts elsewhere.
        hard_filters = {k: v for k, v in state.filters.items() if not k.startswith("preferred_")}

        # AI-5: critic→retriever feedback loop. When the critic flagged
        # unsupported claims, feed them back as retrieval queries so the
        # next iteration can surface the missing evidence instead of
        # re-fetching the exact same pages.
        if state.iterations > 0 and state.critique_issues:
            added = 0
            for issue in state.critique_issues:
                claim = issue.removeprefix("Unsupported claim: ").strip()
                if claim and issue.startswith("Unsupported claim: ") and claim not in queries:
                    queries.append(claim[:200])
                    added += 1
            if added:
                state.log(self.name, f"critic-driven re-retrieval: +{added} follow-up queries")

        merged: dict[str, object] = {}
        for query in queries:
            result = ctx.pipeline.retrieve(
                query,
                project_id=state.project_id,
                filters=hard_filters,
                top_k=ctx.settings.retrieval.top_k,
                trace=ctx.trace,
            )
            for item in result.items:
                existing = merged.get(item.chunk_id)
                if existing is None:
                    merged[item.chunk_id] = item
                elif item.final_score > existing.final_score:
                    merged[item.chunk_id] = item

        items = sorted(merged.values(), key=lambda i: -i.final_score)[: budget.max_retrieved_chunks]
        self._record_retrieved(ctx, len(items))
        state.evidence = EvidenceSet(query=state.question, items=items, mode=ctx.settings.retrieval.mode)
        state.iterations += 1
        state.log(self.name, f"iteration {state.iterations}: {len(items)} evidence items (best={state.evidence.best_score:.3f})")
        return state

    @staticmethod
    def _record_retrieved(ctx: AgentContext, count: int) -> None:
        budget = ctx.extra.get("budget")
        if budget is not None:
            budget.record_retrieved(count)
