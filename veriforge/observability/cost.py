"""Cost accounting for model usage (spec §7.7 model request record, §12.2)."""

from __future__ import annotations

import logging
from dataclasses import dataclass, field

logger = logging.getLogger(__name__)

# USD per 1M tokens. Placeholder pricing table; extend per provider/model.
PRICING: dict[str, dict[str, float]] = {
    "mock-fast": {"input": 0.05, "output": 0.15},
    "mock-strong": {"input": 0.30, "output": 1.20},
    "gpt-4o-mini": {"input": 0.15, "output": 0.60},
    "gpt-4o": {"input": 2.50, "output": 10.00},
    "claude-haiku-4-5": {"input": 0.80, "output": 4.00},
    "claude-sonnet-5": {"input": 3.00, "output": 15.00},
    "llama3.1": {"input": 0.0, "output": 0.0},  # local serving: infra cost only
    "bge-m3": {"input": 0.02, "output": 0.0},
}

_FALLBACK_PRICING = {"input": 0.30, "output": 1.20}
_WARNED_MODELS: set[str] = set()


def estimate_cost(model_name: str, input_tokens: int, output_tokens: int) -> float:
    pricing = PRICING.get(model_name)
    if pricing is None:
        if model_name not in _WARNED_MODELS:
            _WARNED_MODELS.add(model_name)
            logger.warning(
                "no pricing entry for model '%s'; using conservative fallback "
                "(input %.2f / output %.2f USD per 1M tokens) — extend "
                "observability.cost.PRICING for accurate cost gates",
                model_name,
                _FALLBACK_PRICING["input"],
                _FALLBACK_PRICING["output"],
            )
        pricing = _FALLBACK_PRICING
    cost = (input_tokens * pricing["input"] + output_tokens * pricing["output"]) / 1_000_000
    return round(cost, 6)


@dataclass
class BudgetState:
    """Tracks per-request consumption against the configured budget."""

    total_tokens: int = 0
    model_calls: int = 0
    estimated_cost_usd: float = 0.0
    retrieved_chunks: int = 0
    elapsed_seconds: float = 0.0
    violations: list[str] = field(default_factory=list)

    def record_call(self, model_name: str, input_tokens: int, output_tokens: int, latency_ms: float = 0.0) -> float:
        self.model_calls += 1
        self.total_tokens += input_tokens + output_tokens
        self.elapsed_seconds += latency_ms / 1000.0
        cost = estimate_cost(model_name, input_tokens, output_tokens)
        self.estimated_cost_usd = round(self.estimated_cost_usd + cost, 6)
        return cost

    def record_retrieved(self, chunk_count: int) -> None:
        """Track how many chunks retrieval surfaced (budget visibility)."""
        self.retrieved_chunks += chunk_count

    def exceeded(self, budget: object) -> list[str]:
        """Return violated budget constraints (empty = within budget)."""
        violations: list[str] = []
        max_tokens = getattr(budget, "max_total_tokens", None)
        max_calls = getattr(budget, "max_model_calls", None)
        max_cost = getattr(budget, "max_estimated_cost_usd", None)
        max_chunks = getattr(budget, "max_retrieved_chunks", None)
        max_latency = getattr(budget, "max_latency_seconds", None)
        if max_tokens is not None and self.total_tokens > max_tokens:
            violations.append(f"token budget exceeded: {self.total_tokens} > {max_tokens}")
        if max_calls is not None and self.model_calls > max_calls:
            violations.append(f"model call budget exceeded: {self.model_calls} > {max_calls}")
        if max_cost is not None and self.estimated_cost_usd > max_cost:
            violations.append(f"cost budget exceeded: {self.estimated_cost_usd} > {max_cost}")
        if max_chunks is not None and self.retrieved_chunks > max_chunks:
            violations.append(f"retrieved chunk budget exceeded: {self.retrieved_chunks} > {max_chunks}")
        if max_latency is not None and self.elapsed_seconds > max_latency:
            violations.append(f"latency budget exceeded: {self.elapsed_seconds:.1f}s > {max_latency}s")
        return violations


class CostAccountant:
    """Aggregates cost across traces for the dashboard."""

    def __init__(self) -> None:
        self._by_model: dict[str, dict[str, float]] = {}

    def record(self, model_name: str, input_tokens: int, output_tokens: int) -> float:
        cost = estimate_cost(model_name, input_tokens, output_tokens)
        entry = self._by_model.setdefault(model_name, {"calls": 0.0, "input_tokens": 0.0, "output_tokens": 0.0, "cost_usd": 0.0})
        entry["calls"] += 1
        entry["input_tokens"] += input_tokens
        entry["output_tokens"] += output_tokens
        entry["cost_usd"] = round(entry["cost_usd"] + cost, 6)
        return cost

    def summary(self) -> dict[str, dict[str, float]]:
        return {model: dict(stats) for model, stats in self._by_model.items()}

    def total_cost(self) -> float:
        return round(sum(s["cost_usd"] for s in self._by_model.values()), 6)
