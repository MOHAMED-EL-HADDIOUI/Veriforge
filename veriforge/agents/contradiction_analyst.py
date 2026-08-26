"""Contradiction analyst: rule-based claim conflicts across evidence (§7.10)."""

from __future__ import annotations

import re
from datetime import datetime

from veriforge.agents.base import BaseAgent
from veriforge.agents.context import AgentContext
from veriforge.agents.state import AgentState
from veriforge.graph.contradictions import Contradiction, ContradictionDetector, extract_claims

_WORD = re.compile(r"[a-z0-9_/.-]{2,}")
_STOP = {
    "the", "a", "an", "and", "or", "of", "in", "on", "for", "to", "is", "was",
    "are", "were", "be", "been", "with", "by", "from", "that", "this", "which",
    "what", "when", "who", "how", "why", "does", "did", "do", "has", "have",
    "had", "it", "its", "as", "at", "after", "before", "between", "about",
    "into", "over", "under", "than", "then", "there", "these", "those", "use",
    "used", "using", "can", "could", "should", "would", "will", "may", "might",
    "please", "provide", "explain", "describe", "identify", "list", "show",
}


def _parse_dt(value: str | None) -> datetime | None:
    if not value:
        return None
    try:
        return datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return None


def _stem(token: str) -> str:
    """Light suffix folding so 'keys'/'tokens' match 'key'/'token'.

    Exact-token matching made the relevance partition flip on trivial
    morphology (plural vs singular), silently downgrading genuine conflicts
    to warnings.
    """
    if len(token) > 3 and token.endswith("s") and not token.endswith("ss"):
        return token[:-1]
    return token


def _tokens(text: str) -> set[str]:
    return {_stem(t) for t in _WORD.findall(text.lower()) if t not in _STOP}


def _split_by_relevance(
    contradictions: list[Contradiction], question: str
) -> tuple[list[Contradiction], list[Contradiction]]:
    """Partition contradictions into question-relevant and tangential.

    A contradiction is relevant when most of the question's salient tokens
    appear in the conflict's subject/predicate/explanation — i.e. the
    disagreement is *about* what was asked. Incidental overlap (e.g. the
    shared service name alone) is not enough: an off-topic stale-auth
    conflict retrieved alongside an impact analysis must stay a warning,
    not force the answer to CONTRADICTED.
    """
    q_tokens = _tokens(question)
    if not q_tokens:
        return [], list(contradictions)
    relevant: list[Contradiction] = []
    tangential: list[Contradiction] = []
    for c in contradictions:
        c_text = f"{c.subject} {c.predicate} {c.explanation}"
        overlap = len(q_tokens & _tokens(c_text))
        if overlap / len(q_tokens) >= 0.6:
            relevant.append(c)
        else:
            tangential.append(c)
    return relevant, tangential


class ContradictionAnalystAgent(BaseAgent):
    name = "contradiction_analyst"

    def execute(self, state: AgentState, ctx: AgentContext) -> AgentState:
        if not state.evidence or not state.evidence.items:
            return state

        detector = ctx.detector or ContradictionDetector()
        claims = []
        for item in state.evidence.items:
            claims.extend(
                extract_claims(
                    item.text,
                    chunk_id=item.chunk_id,
                    document_id=item.document_id,
                    source_uri=item.source_uri,
                    version=item.version,
                    updated_at=_parse_dt(item.updated_at),
                )
            )

        contradictions = detector.detect(claims)
        # Evidence-first: a contradiction only matters if it touches the
        # question's subject. Conflicts in retrieved-but-off-topic passages
        # (e.g. stale auth docs retrieved alongside an impact analysis) must
        # not force the answer to CONTRADICTED — surface them as warnings
        # instead, so the report can note them without abstaining.
        relevant, tangential = _split_by_relevance(contradictions, state.question)
        if tangential:
            for c in tangential:
                state.log(
                    self.name,
                    f"tangential contradiction on {c.subject}/{c.predicate} "
                    f"(not question-relevant) noted as warning",
                )
        contradictions = relevant
        # Confirm candidates through the model gateway when available (the
        # mock deterministically confirms; real providers can veto false ones).
        if contradictions and ctx.gateway is not None:
            candidate = contradictions[0]
            prompt = ctx.registry.render(
                "contradiction_analyst",
                candidate=(
                    f"{candidate.subject} / {candidate.predicate}: "
                    f"{candidate.explanation}"
                ),
            )
            result = ctx.gateway.call(
                "contradictions", prompt, model_class="strong",
                expect_json=True, trace=ctx.trace, attributes={"agent": self.name},
                budget_state=ctx.extra.get("budget"),
            )
            confirmed = (result.structured or {}).get("confirmed", True)
            if confirmed is False:
                state.log(self.name, "model vetoed top contradiction candidate")
                contradictions = contradictions[1:]

        state.contradictions = contradictions
        if state.evidence is not None:
            state.evidence.contradictions_detected = len(contradictions)
        for c in contradictions:
            state.log(self.name, f"contradiction on {c.subject}/{c.predicate} score={c.score} ({c.severity})")
        return state
