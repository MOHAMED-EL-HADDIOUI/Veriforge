"""Reranking and evidence scoring (spec §7.5).

A dependency-free cross-encoder approximation (lexical + structural features)
stands in for BGE-reranker; swap in a real cross-encoder behind the same
interface for production.
"""

from __future__ import annotations

import re
from datetime import UTC, datetime

from veriforge.retrieval.evidence import EvidenceItem

# Evidence score weights (spec §7.5 — tunable, evaluated on golden set).
# AI-2 fix: the fused RRF relevance (hybrid ranking agreement) is a first-class
# signal here — before it was computed and discarded, leaving the §7.5 weights
# over lexical heuristics only. It is deliberately small and gated (see
# compute_final_scores) because it is ranking-only, not quality.
W_SEMANTIC = 0.32
W_KEYWORD = 0.22
W_RERANKER = 0.14
W_FRESHNESS = 0.10
W_AUTHORITY = 0.10
W_AGREEMENT = 0.03
W_RELEVANCE = 0.06

# Source authority prior by source type.
AUTHORITY: dict[str, float] = {
    "openapi": 0.9,
    "github_repository": 0.85,
    "pdf": 0.7,
    "url": 0.6,
    "file": 0.65,
    "github_issue": 0.55,
    "github_pull_request": 0.55,
    "text": 0.6,
}

_WORD = re.compile(r"[a-z0-9_/.-]{2,}")


def lexical_overlap(query: str, text: str) -> float:
    q = set(_WORD.findall(query.lower()))
    t = set(_WORD.findall(text.lower()))
    if not q:
        return 0.0
    return len(q & t) / len(q)


def freshness_score(updated_at: str | None, halflife_days: float = 180.0, now: datetime | None = None) -> float:
    """Exponential-decay freshness: 1.0 today, 0.5 at the halflife."""
    if not updated_at:
        return 0.5  # unknown age is neutral
    try:
        updated = datetime.fromisoformat(updated_at.replace("Z", "+00:00"))
    except ValueError:
        return 0.5
    now = now or datetime.now(UTC)
    if updated.tzinfo is None:
        updated = updated.replace(tzinfo=UTC)
    age_days = max(0.0, (now - updated).total_seconds() / 86400)
    return round(2.0 ** (-age_days / halflife_days), 4)


class Reranker:
    """Approximate cross-encoder using lexical + structural features."""

    def rerank(self, query: str, items: list[EvidenceItem]) -> list[EvidenceItem]:
        for item in items:
            overlap = lexical_overlap(query, item.text)
            # Bonus for exact identifiers/versions present in the query.
            identifiers = re.findall(r"[A-Za-z0-9_/.-]*(?:/[A-Za-z0-9_{}-]+)+|v?\d+\.\d+", query)
            ident_bonus = 0.15 * sum(1 for ident in identifiers if ident.lower() in item.text.lower())
            section_bonus = 0.05 if item.section_path else 0.0
            item.reranker_score = min(1.0, overlap * 0.7 + ident_bonus + section_bonus)
        return items


def compute_final_scores(items: list[EvidenceItem], halflife_days: float = 180.0) -> list[EvidenceItem]:
    """Blend sub-scores into the spec §7.5 evidence score."""
    for item in items:
        item.freshness_score = freshness_score(item.updated_at, halflife_days)
        source_type = item.metadata.get("source_type", "text")
        item.authority_score = AUTHORITY.get(source_type, 0.6)
        # RRF relevance is a *ranking* signal — after max-normalization the
        # rank-1 chunk is always 1.0 regardless of how irrelevant it is. A
        # flat additive weight therefore inflates out-of-domain retrievals.
        # Gate it by content agreement before it may boost the score (AI-2).
        # keyword_score is also top-normalized per query (BM25 max scaling),
        # so treat only the raw semantic score as an absolute-quality gate;
        # keyword evidence may unlock a discounted share of the boost.
        content_gate = max(item.semantic_score, 0.3 * item.keyword_score)
        relevance_boost = item.relevance_score * content_gate
        item.final_score = round(
            W_RELEVANCE * relevance_boost
            + W_SEMANTIC * item.semantic_score
            + W_KEYWORD * item.keyword_score
            + W_RERANKER * item.reranker_score
            + W_FRESHNESS * item.freshness_score
            + W_AUTHORITY * item.authority_score
            + W_AGREEMENT * item.agreement_score,
            4,
        )
    items.sort(key=lambda i: -i.final_score)
    return items


def agreement_boost(items: list[EvidenceItem]) -> None:
    """Raise agreement_score for items from distinct docs that co-rank highly
    and share tokens (cross-source agreement signal, spec §7.5)."""
    for i, a in enumerate(items):
        a_tokens = set(_WORD.findall(a.text.lower()))
        agreements = 0
        for j, b in enumerate(items):
            if i == j or b.document_id == a.document_id:
                continue
            b_tokens = set(_WORD.findall(b.text.lower()))
            if a_tokens and len(a_tokens & b_tokens) / min(len(a_tokens), len(b_tokens)) > 0.25:
                agreements += 1
        a.agreement_score = min(1.0, agreements * 0.25)
