"""User feedback loop (spec §12.4, FR-014).

Feedback is stored verbatim and becomes an evaluation candidate only after
review — it is never used for training without validation.
"""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Literal

from pydantic import BaseModel, Field

from veriforge.core.ids import new_id
from veriforge.core.store import JsonlStore

FeedbackCategory = Literal[
    "correct",
    "partially_correct",
    "incorrect_answer",
    "incorrect_citation",
    "outdated_source",
    "missing_source",
    "unsafe_action",
    "unclear_response",
]


class FeedbackEntry(BaseModel):
    id: str = Field(default_factory=lambda: new_id("fb"))
    trace_id: str | None = None
    request_id: str | None = None
    citation_id: str | None = None
    category: FeedbackCategory
    rating: int | None = None  # optional 1-5
    comment: str | None = None
    created_at: str = Field(default_factory=lambda: datetime.now(UTC).isoformat())


class FeedbackStore:
    def __init__(self, store: JsonlStore) -> None:
        self.store = store

    def add(self, entry: FeedbackEntry) -> FeedbackEntry:
        self.store.put(entry.model_dump())
        return entry

    def for_trace(self, trace_id: str) -> list[FeedbackEntry]:
        return [FeedbackEntry.model_validate(r) for r in self.store.find(lambda r: r.get("trace_id") == trace_id)]

    def all(self) -> list[FeedbackEntry]:
        return [FeedbackEntry.model_validate(r) for r in self.store.all()]

    def category_counts(self) -> dict[str, int]:
        counts: dict[str, int] = {}
        for entry in self.all():
            counts[entry.category] = counts.get(entry.category, 0) + 1
        return counts
