"""Feedback review pool (spec §12.4, AI-9).

Feedback is stored verbatim and becomes an evaluation candidate only after
review — it is never used for training without validation. This module is the
bridge that was previously missing: it selects the feedback entries worth
promoting into the golden dataset (low ratings plus safety/outdated-source
categories regardless of rating) and summarises them so evaluation runs and
the dashboard can surface the open review queue.
"""

from __future__ import annotations

from typing import Any

from veriforge.observability.feedback import FeedbackEntry, FeedbackStore

# Categories that deserve review no matter the rating — they map onto gates
# (safety/abstention) the harness enforces, so they are prioritised by default.
_PRIORITY_CATEGORIES = {"incorrect_answer", "incorrect_citation", "missing_source", "unsafe_action", "outdated_source"}


def candidate(entry: FeedbackEntry) -> bool:
    """True when the entry is worth reviewing as a golden-case candidate."""
    if entry.category in _PRIORITY_CATEGORIES:
        return True
    if entry.rating is not None and entry.rating <= 2:
        return True
    return False


def summarize(pool: list[FeedbackEntry], limit: int = 50) -> dict[str, Any]:
    """Summarise a candidate pool for reports and the dashboard."""
    capped = pool[:limit]
    by_category: dict[str, int] = {}
    for entry in pool:
        by_category[entry.category] = by_category.get(entry.category, 0) + 1
    return {
        "candidates_total": len(pool),
        "listed": [
            {
                "id": e.id,
                "investigation_id": e.request_id,
                "trace_id": e.trace_id,
                "category": e.category,
                "rating": e.rating,
                "comment": e.comment,
                "created_at": e.created_at,
            }
            for e in capped
        ],
        "by_category": by_category,
    }


def review_pool(feedback_store: FeedbackStore, limit: int = 50) -> dict[str, Any]:
    """The open feedback review queue, newest first."""
    candidates = [e for e in feedback_store.all() if candidate(e)]
    candidates.sort(key=lambda e: e.created_at, reverse=True)
    return summarize(candidates, limit)