"""Contradiction detection pipeline (spec §7.10, FR-012).

Workflow: extract claims -> normalize entities/values -> group by
(subject, predicate) -> compare values and temporal scope -> score ->
store with provenance -> expose warnings to users and agents.

The deterministic detector below handles value conflicts, status conflicts
and version supersession. An optional LLM judge callable can refine pairs.
"""

from __future__ import annotations

import re
from collections.abc import Callable
from datetime import datetime
from typing import Any

from pydantic import BaseModel, Field

from veriforge.core.ids import new_id

# ---------------------------------------------------------------------------
# Claim extraction (rule-based; LLM extraction is layered on in agents)
# ---------------------------------------------------------------------------

# Subjects may span up to three tokens so "/v1/payments endpoint" survives
# as one subject instead of the bare noun "endpoint".
_SUBJ = r"(?P<subject>(?:[A-Za-z0-9_/.-]+\s+){0,2}?[A-Za-z0-9_/.-]+)"

_CLAIM_PATTERNS: list[tuple[str, re.Pattern[str]]] = [
    ("status", re.compile(_SUBJ + r"\s+(?:is|was|has been|is now|is marked)\s+(?P<value>deprecated|removed|active|stable|experimental|disabled|enabled|obsolete|sunset)\b", re.I)),
    ("uses", re.compile(_SUBJ + r"\s+(?:uses|requires|uses the|relies on)\s+(?P<value>[A-Za-z0-9_/. -]+?)(?:\s+(?:for|since|in|from|and|but)\b|[.,;]|$)", re.I)),
    ("replaced_by", re.compile(_SUBJ + r"\s+(?:was|is|has been)\s+replaced by\s+(?P<value>[A-Za-z0-9_/.-]+)", re.I)),
    ("default_value", re.compile(r"(?:the\s+)?default(?:\s+(?:value|timeout|limit|port|mode))?\s+(?:for|of)?\s*(?P<subject>[A-Za-z0-9_/.-]+)?\s+(?:is|was)\s+(?P<value>[A-Za-z0-9_.-]+)", re.I)),
    ("auth_mechanism", re.compile(_SUBJ + r"\s+(?:authentication|auth)\s+(?:mechanism|method)?\s*(?:is|was|uses)\s+(?P<value>[A-Za-z0-9_ -]+?)(?:[.,;]|$)", re.I)),
    ("version_fact", re.compile(r"(?:since|from|in|as of)\s+version\s+(?P<value>[0-9][0-9.]*),?\s+(?P<subject>[A-Za-z0-9_/. -]+?)(?:\s+(?:is|was|has been|requires|uses)\b|[.,;])", re.I)),
]

_VALUE_SYNONYMS = {
    "oauth2": "oauth2", "oauth 2.0": "oauth2", "oauth2.0": "oauth2",
    "api key": "api_key", "api keys": "api_key", "api-key": "api_key", "apikey": "api_key",
    "jwt": "jwt", "bearer token": "jwt", "bearer tokens": "jwt",
    "deprecated": "deprecated", "obsolete": "deprecated", "sunset": "deprecated",
    "active": "active", "stable": "active", "enabled": "active",
    "removed": "removed", "disabled": "removed",
}


class Claim(BaseModel):
    id: str = Field(default_factory=lambda: new_id("claim"))
    subject: str
    predicate: str
    value: str
    text: str
    chunk_id: str | None = None
    document_id: str | None = None
    source_uri: str | None = None
    version: str | None = None
    updated_at: datetime | None = None
    confidence: float = 0.6

    @property
    def group_key(self) -> str:
        return f"{_norm(self.subject)}::{_norm(self.predicate)}"


class Contradiction(BaseModel):
    id: str = Field(default_factory=lambda: new_id("ctr"))
    subject: str
    predicate: str
    claim_a_id: str
    claim_b_id: str
    score: float
    severity: str = "warning"  # info | warning | conflict
    explanation: str = ""
    resolution_hint: str | None = None
    provenance: dict[str, Any] = Field(default_factory=dict)


def _norm(text: str) -> str:
    return re.sub(r"[^a-z0-9]+", "_", text.lower()).strip("_")


def _norm_value(value: str) -> str:
    key = value.strip().lower()
    return _VALUE_SYNONYMS.get(key, _norm(key))


def extract_claims(
    text: str,
    chunk_id: str | None = None,
    document_id: str | None = None,
    source_uri: str | None = None,
    version: str | None = None,
    updated_at: datetime | None = None,
) -> list[Claim]:
    claims: list[Claim] = []
    for predicate, pattern in _CLAIM_PATTERNS:
        for match in pattern.finditer(text):
            subject = (match.group("subject") or "").strip(" .,;:")
            subject = re.sub(r"^(?:the|a|an)\s+", "", subject, flags=re.I).strip()
            value = (match.group("value") or "").strip(" .,;:")
            if not subject or not value or len(value) > 80:
                continue
            claims.append(
                Claim(
                    subject=subject,
                    predicate=predicate,
                    value=value,
                    text=match.group(0).strip(),
                    chunk_id=chunk_id,
                    document_id=document_id,
                    source_uri=source_uri,
                    version=version,
                    updated_at=updated_at,
                )
            )
    return claims


# ---------------------------------------------------------------------------
# Contradiction detector
# ---------------------------------------------------------------------------

ClaimPairJudge = Callable[[Claim, Claim], float | None]


class ContradictionDetector:
    """Groups claims and scores conflicting pairs.

    A contradiction is only raised when claims refer to the same normalized
    subject and predicate but assert different values. Different *versions*
    or *dates* produce a ``version_superseded`` resolution hint instead of a
    hard conflict whenever the temporal ordering is clear.
    """

    def __init__(self, judge: ClaimPairJudge | None = None) -> None:
        self.judge = judge

    def detect(self, claims: list[Claim]) -> list[Contradiction]:
        groups: dict[str, list[Claim]] = {}
        for claim in claims:
            groups.setdefault(claim.group_key, []).append(claim)

        contradictions: list[Contradiction] = []
        for group in groups.values():
            if len(group) < 2:
                continue
            for i, a in enumerate(group):
                for b in group[i + 1 :]:
                    contradiction = self._compare(a, b)
                    if contradiction:
                        contradictions.append(contradiction)
        contradictions.sort(key=lambda c: c.score, reverse=True)
        return contradictions

    def _compare(self, a: Claim, b: Claim) -> Contradiction | None:
        value_a, value_b = _norm_value(a.value), _norm_value(b.value)
        if value_a == value_b:
            return None  # agreement, not contradiction

        # Optional LLM judge refinement: may veto (None) or rescore.
        if self.judge is not None:
            judged = self.judge(a, b)
            if judged is None:
                return None
            base = judged
        else:
            base = 0.55

        score = base
        explanation_bits = [
            f"Sources disagree on {a.predicate} of '{a.subject}': "
            f"'{a.value}' vs '{b.value}'."
        ]
        resolution_hint: str | None = None
        severity = "warning"

        # Temporal comparison: prefer the newer source when dates are known
        # and meaningfully different. Small gaps (e.g. same ingestion batch)
        # carry no signal and must not escalate severity on their own.
        if a.version and b.version and a.version != b.version:
            severity = "info"
            score = max(0.3, score - 0.2)
            resolution_hint = f"version_scoped: '{a.value}' applies to v{a.version}; '{b.value}' to v{b.version}."
            explanation_bits.append("The claims refer to different versions, so this may be expected evolution.")
        elif (
            a.updated_at
            and b.updated_at
            and abs((a.updated_at - b.updated_at).total_seconds()) >= 86400
        ):
            newer = a if a.updated_at > b.updated_at else b
            older = b if newer is a else a
            days = abs((a.updated_at - b.updated_at).days)
            score = min(1.0, score + 0.15)
            resolution_hint = (
                f"version_superseded: prefer '{newer.value}' from the newer source "
                f"({newer.updated_at.date()}) over '{older.value}' ({older.updated_at.date()}, {days}d older)."
            )
            explanation_bits.append(
                f"The newer source ({newer.updated_at.date()}) says '{newer.value}'."
            )

        if score >= 0.7:
            severity = "conflict"
        return Contradiction(
            subject=a.subject,
            predicate=a.predicate,
            claim_a_id=a.id,
            claim_b_id=b.id,
            score=round(score, 3),
            severity=severity,
            explanation=" ".join(explanation_bits),
            resolution_hint=resolution_hint,
            provenance={
                "a": {"chunk_id": a.chunk_id, "source_uri": a.source_uri, "version": a.version},
                "b": {"chunk_id": b.chunk_id, "source_uri": b.source_uri, "version": b.version},
            },
        )
