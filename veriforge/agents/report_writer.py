"""Report writer: compose the final cited answer and decide the status (§7.9)."""

from __future__ import annotations

from veriforge.agents.base import BaseAgent
from veriforge.agents.context import AgentContext
from veriforge.agents.state import AgentState


class ReportWriterAgent(BaseAgent):
    name = "report_writer"

    def execute(self, state: AgentState, ctx: AgentContext) -> AgentState:
        quality = ctx.settings.quality
        evidence = state.evidence
        severe = bool(state.contradictions) and any(c.severity == "conflict" for c in state.contradictions)

        # --- action requests: the approval gate is the terminal outcome -------
        if state.requires_action and state.pending_action is not None:
            state.status = "REQUIRES_APPROVAL"
            pa = state.pending_action
            sections: list[str] = []
            if state.draft:
                sections.append(state.draft)
            if state.contradictions:
                lines = ["**Contradictions detected between sources:**"]
                lines += [f"- {c.explanation}" for c in state.contradictions[:3]]
                sections.append("\n".join(lines))
            sections.append(
                f"**Proposed action (not executed):** {pa.description} — tool `{pa.tool}` requires "
                f"human approval ({pa.reason})."
            )
            state.answer = "\n\n".join(sections)
            state.confidence = round(min(0.9, max(state.support_ratio, 0.3)), 3)
            state.log(self.name, "status=REQUIRES_APPROVAL (human approval gate)")
            return state

        # --- abstention gates (spec §7.9) --------------------------------
        no_evidence = evidence is None or not evidence.items
        if severe:
            state.status = "CONTRADICTED"
            state.confidence = round(max(0.1, state.support_ratio * 0.5), 3)
            state.abstention_reason = (
                "Sources materially disagree on this question; VeriForge surfaces the "
                "conflict instead of picking a side."
            )
            state.answer = "\n\n".join(self._contradiction_sections(state))
            state.log(self.name, "status=CONTRADICTED (sources conflict)")
            return state

        if no_evidence or evidence.best_score < quality.support_threshold:
            state.status = "INSUFFICIENT_EVIDENCE"
            state.abstention_reason = (
                "Retrieved evidence is empty or below the support threshold "
                f"({quality.support_threshold}). VeriForge abstains instead of guessing."
            )
            state.answer = (
                "I cannot answer this confidently: the available evidence is insufficient. "
                "Add or sync the relevant sources and retry."
            )
            state.confidence = 0.0 if no_evidence else round(evidence.best_score, 3)
            state.log(self.name, f"abstained: {state.abstention_reason}")
            return state

        # --- confidence model -------------------------------------------------
        confidence = 0.0
        if state.verdicts:
            confidence = state.support_ratio
        if not state.critique_passed:
            confidence *= 0.7
        if state.contradictions:
            confidence *= 0.85
        if no_evidence is False and evidence.items:
            freshness = max(i.freshness_score for i in evidence.top(3))
            confidence = 0.8 * confidence + 0.2 * freshness
        state.confidence = round(min(1.0, confidence), 3)

        # --- compose final answer ---------------------------------------------
        sections: list[str] = []
        if state.draft:
            sections.append(state.draft)

        if state.contradictions:
            lines = ["**Contradictions detected between sources:**"]
            for c in state.contradictions[:3]:
                lines.append(f"- {c.explanation}" + (f" _Suggested resolution: {c.resolution_hint}_" if c.resolution_hint else ""))
            sections.append("\n".join(lines))

        if not state.critique_passed and state.critique_issues:
            sections.append("Note: the reviewer flagged open issues: " + "; ".join(state.critique_issues[:3]))

        answer_text = "\n\n".join(sections)
        data = self.call_json(
            ctx, "report", "", "report_writer", state,
            question=state.question, draft=answer_text,
        )
        final = (data.get("final") or "").strip()
        state.answer = final or answer_text

        # --- status decision ---------------------------------------------------
        if state.requires_action:
            state.status = "REQUIRES_APPROVAL"
        elif state.contradictions and any(c.severity == "conflict" for c in state.contradictions):
            state.status = "CONTRADICTED"
        elif state.support_ratio >= 0.75 and state.critique_passed:
            state.status = "SUPPORTED"
        elif state.support_ratio >= 0.5:
            state.status = "PARTIALLY_SUPPORTED"
        else:
            state.status = "INSUFFICIENT_EVIDENCE"
            state.abstention_reason = state.abstention_reason or (
                f"Only {state.support_ratio:.0%} of extracted claims verified against evidence."
            )

        # Low confidence forces abstention even with some support.
        if state.status in ("SUPPORTED", "PARTIALLY_SUPPORTED") and state.confidence < quality.confidence_threshold:
            state.status = "INSUFFICIENT_EVIDENCE"
            state.abstention_reason = (
                f"Confidence {state.confidence:.2f} is below the threshold "
                f"{quality.confidence_threshold}; abstaining rather than asserting."
            )
        state.log(self.name, f"status={state.status} confidence={state.confidence}")
        return state

    @staticmethod
    def _contradiction_sections(state: AgentState) -> list[str]:
        sections: list[str] = []
        if state.draft:
            sections.append(state.draft)
        lines = ["**Contradictions detected between sources:**"]
        for c in state.contradictions[:3]:
            lines.append(
                f"- {c.explanation}"
                + (f" _Suggested resolution: {c.resolution_hint}_" if c.resolution_hint else "")
            )
        sections.append("\n".join(lines))
        sections.append("VeriForge abstains from a definitive answer until the conflicting sources are reconciled.")
        return sections
