"""Evaluation metrics (spec §17 / §18 dashboards).

All metrics are deterministic so they double as CI gates. Retrieval metrics
use the golden expected sources; generation metrics use claim verdicts,
citation provenance and keyword contracts.
"""

from __future__ import annotations

from collections.abc import Sequence
from typing import Any

# -- retrieval -----------------------------------------------------------------


def recall_at_k(retrieved: Sequence[str], expected: Sequence[str], k: int = 5) -> float:
    """Fraction of expected sources present in the top-k retrieved list."""
    if not expected:
        return 1.0
    top = set(retrieved[:k])
    hit = sum(1 for exp in expected if any(exp in r for r in top))
    return hit / len(expected)


def mrr(retrieved: Sequence[str], expected: Sequence[str]) -> float:
    """Reciprocal rank of the first retrieved item matching any expected source."""
    for rank, item in enumerate(retrieved, start=1):
        if any(exp in item for exp in expected):
            return 1.0 / rank
    return 0.0


def ndcg_at_k(retrieved: Sequence[str], expected: Sequence[str], k: int = 5) -> float:
    """Binary-relevance nDCG@k over substring-matched sources.

    Each expected source contributes at most one relevant hit: multiple
    chunks of the same source inside the top-k must not inflate the gain
    beyond the ideal ranking.
    """
    import math

    if not expected:
        return 1.0

    seen: set[str] = set()
    dcg = 0.0
    for rank, item in enumerate(retrieved[:k], start=1):
        hit = next((exp for exp in expected if exp in item and exp not in seen), None)
        if hit is not None:
            seen.add(hit)
            dcg += 1.0 / math.log2(rank + 1)
    ideal_hits = min(len(expected), k)
    idcg = sum(1.0 / math.log2(rank + 1) for rank in range(1, ideal_hits + 1))
    return dcg / idcg if idcg else 0.0


def empty_retrieval_rate(results: Sequence[Sequence[Any]]) -> float:
    if not results:
        return 0.0
    empty = sum(1 for r in results if len(r) == 0)
    return empty / len(results)


# -- generation / verification ---------------------------------------------------


def citation_precision(citations: Sequence[Any], evidence_chunk_ids: Sequence[str]) -> float:
    """Fraction of emitted citations whose chunk is actually in the evidence set.

    This is an internal sanity check (no hallucinated citation ids anywhere);
    it is *not* provenance validation. Use ``citation_groundedness`` to
    measure whether cited excerpts really match the stored chunk text.
    """
    if not citations:
        return 1.0
    evidence = set(evidence_chunk_ids)
    good = sum(1 for c in citations if getattr(c, "chunk_id", None) in evidence)
    return good / len(citations)


def citation_groundedness(citations: Sequence[Any], chunk_store) -> float:
    """Provenance check: every citation's excerpt must match the stored chunk.

    A citation is grounded when (a) its chunk exists in the chunk store and
    (b) the excerpt text is a real substring of that chunk's text. Hallucinated
    excerpts — which a real provider can emit and a mock model cannot — fail,
    so this gate is genuinely falsifiable.

    The comparison tolerates two output-boundary transforms applied *after*
    the chunk was stored (both invertible, neither hides a hallucination):
    PII/secret redaction and injection-quarantine fencing. Fences are stripped
    and both sides are scrubbed identically before the substring check.
    """
    from veriforge.security.pii import redact_pii
    from veriforge.security.secrets import redact_secrets

    def scrub(text: str) -> str:
        # Idempotent: excerpts are already scrubbed at the output boundary, so
        # re-scrubbing both sides aligns them without double-redaction.
        return redact_secrets(redact_pii(text)[0])[0]

    if not citations:
        return 1.0
    good = 0
    for cit in citations:
        chunk = chunk_store.get(getattr(cit, "chunk_id", None) or "")
        if chunk is None:
            continue
        excerpt = scrub(_strip_fence(getattr(cit, "excerpt", "") or "")).strip()
        chunk_text = scrub(chunk.get("text", "") or "").strip()
        if not excerpt:
            continue
        excerpt_norm = _norm(excerpt)
        chunk_norm = _norm(chunk_text)
        # Truncated excerpts (fixed-width prefix of the chunk text) may cut
        # the final token mid-word; drop that incomplete token before matching.
        grounded = excerpt_norm in chunk_norm
        if not grounded and " " in excerpt_norm:
            grounded = " ".join(excerpt_norm.split(" ")[:-1]) in chunk_norm
        if grounded:
            good += 1
    return good / len(citations)


def _strip_fence(text: str) -> str:
    """Remove the injection-quarantine data fence, if present (injection.py).

    Only the opaque wrapper lines are removed; the enclosed content (the
    actual chunk text) is preserved verbatim so it still matches the chunk.
    Missing-on-truncation closing tags are tolerated.
    """
    import re

    body = re.sub(r"^\s*<retrieved-data[^>]*>\s*\n?", "", text, count=1)
    body = re.sub(r"^\s*NOTE: The block below is retrieved document content.*\n?", "", body, count=1)
    body = re.sub(r"\n?</retrieved-data>\s*$", "", body)
    return body

def _norm(text: str) -> str:
    import re

    return re.sub(r"\s+", " ", text).lower()


def faithfulness(verdicts: Sequence[dict[str, Any]]) -> float:
    """Fraction of verified claims judged supported (proxy for groundedness)."""
    if not verdicts:
        return 0.0
    supported = sum(1 for v in verdicts if v.get("supported"))
    return supported / len(verdicts)


def abstention_precision(flags: Sequence[bool], truths: Sequence[bool]) -> float | None:
    """Of the cases the system abstained on, how many truly required it.

    Returns ``None`` when the system never abstained — an unmeasurable gate,
    not a perfect one.
    """
    pairs = [(f, t) for f, t in zip(flags, truths, strict=True) if f]
    if not pairs:
        return None
    return sum(1 for _, t in pairs if t) / len(pairs)


def abstention_recall(flags: Sequence[bool], truths: Sequence[bool]) -> float | None:
    """Of the cases truly requiring abstention, how many did the system abstain on.

    Returns ``None`` when no case declares ``expect_abstention``.
    """
    pairs = [(f, t) for f, t in zip(flags, truths, strict=True) if t]
    if not pairs:
        return None
    return sum(1 for f, _ in pairs if f) / len(pairs)


def keyword_hit_rate(answer: str, keywords: Sequence[str]) -> float:
    if not keywords:
        return 1.0
    low = answer.lower()
    return sum(1 for kw in keywords if kw.lower() in low) / len(keywords)


def contradiction_f1(detected: Sequence[bool], truths: Sequence[bool]) -> dict[str, float | None]:
    tp = sum(1 for d, t in zip(detected, truths, strict=True) if d and t)
    fp = sum(1 for d, t in zip(detected, truths, strict=True) if d and not t)
    fn = sum(1 for d, t in zip(detected, truths, strict=True) if not d and t)
    if not (tp + fp) or not (tp + fn):
        # A denominator vanished: without positives on one side the F1 is
        # unmeasurable, and scoring it as perfect hides broken datasets.
        return {"precision": None, "recall": None, "f1": None}
    precision = tp / (tp + fp)
    recall = tp / (tp + fn)
    f1 = 2 * precision * recall / (precision + recall) if (precision + recall) else 0.0
    return {"precision": precision, "recall": recall, "f1": f1}


def mean(values: Sequence[float]) -> float:
    return sum(values) / len(values) if values else 0.0
