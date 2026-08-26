"""Task-to-model routing (spec §7.7 routing policy)."""

from __future__ import annotations

# Task -> model class. ``fast`` = small/cheap, ``strong`` = capable reasoning.
ROUTING_TABLE: dict[str, str] = {
    "classify": "fast",
    "plan": "fast",
    "rewrite": "fast",
    "extract_claims": "fast",
    "extract_entities": "fast",
    "draft": "strong",
    "verify": "strong",
    "critique": "strong",
    "contradictions": "strong",
    "report": "strong",
    "summary": "fast",
    "safety_classification": "fast",
}


def route_task(task: str) -> str:
    """Return the model class ('fast' | 'strong') for a task name.

    Unknown tasks default to ``strong`` — when in doubt, spend reasoning,
    not correctness (spec §7.7 routing policy).
    """
    return ROUTING_TABLE.get(task, "strong")
