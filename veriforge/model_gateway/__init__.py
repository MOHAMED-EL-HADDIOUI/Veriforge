"""VeriForge model gateway: provider abstraction, routing, budgets, cost."""

from veriforge.model_gateway.base import (
    BudgetExceededError,
    CompletionResult,
    EmbeddingProvider,
    ModelGateway,
)
from veriforge.model_gateway.factory import build_embedder, build_gateway
from veriforge.model_gateway.prompts import PromptRegistry
from veriforge.model_gateway.routing import route_task

__all__ = [
    "CompletionResult",
    "EmbeddingProvider",
    "ModelGateway",
    "BudgetExceededError",
    "build_gateway",
    "build_embedder",
    "route_task",
    "PromptRegistry",
]
