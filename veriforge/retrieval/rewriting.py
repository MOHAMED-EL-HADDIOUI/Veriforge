"""Query understanding: classification + rewriting (spec §7.7).

The Intake stage classifies the question and the query rewriter expands it
into subqueries for better recall. Both run through the model gateway so
mock and real providers share one code path.
"""

from __future__ import annotations

import json
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from veriforge.model_gateway.base import ModelGateway
    from veriforge.model_gateway.prompts import PromptRegistry
    from veriforge.observability.tracing import Trace

QUESTION_TYPES = (
    "factual_question",
    "incident_investigation",
    "api_migration",
    "impact_analysis",
    "architecture_review",
    "repository_onboarding",
    "implementation_plan",
)
RISK_LEVELS = ("low", "medium", "high")


def classify_question(
    gateway: ModelGateway,
    registry: PromptRegistry,
    question: str,
    trace: Trace | None = None,
) -> dict:
    """Classify question type + risk level. Returns {question_type, risk_level}."""
    prompt = registry.render("classifier", question=question)
    result = gateway.call("classify", prompt, model_class="fast", expect_json=True, trace=trace)
    data = result.structured or _safe_json(result.text)
    qtype = data.get("question_type") if isinstance(data, dict) else None
    if qtype not in QUESTION_TYPES:
        qtype = "factual_question"
    risk = data.get("risk_level") if isinstance(data, dict) else None
    if risk not in RISK_LEVELS:
        risk = "low"
    return {"question_type": qtype, "risk_level": risk}


def rewrite_query(
    gateway: ModelGateway,
    registry: PromptRegistry,
    query: str,
    trace: Trace | None = None,
) -> list[str]:
    """Expand the query into retrieval subqueries (always includes the original)."""
    prompt = registry.render("query_rewriter", query=query)
    result = gateway.call("rewrite", prompt, model_class="fast", expect_json=True, trace=trace)
    data = result.structured or _safe_json(result.text)
    subqueries: list[str] = [query]
    if isinstance(data, dict):
        for q in data.get("rewritten", data.get("subqueries", [])):
            if isinstance(q, str) and q.strip() and q.strip() not in subqueries:
                subqueries.append(q.strip())
    return subqueries


def _safe_json(text: str) -> dict:
    try:
        return json.loads(text)
    except (ValueError, TypeError):
        return {}
