"""Shared dependencies handed to every agent."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from veriforge.core.config import Settings
from veriforge.graph.contradictions import ContradictionDetector
from veriforge.graph.store import GraphStore
from veriforge.model_gateway.base import ModelGateway
from veriforge.model_gateway.prompts import PromptRegistry
from veriforge.observability.tracing import Trace
from veriforge.retrieval.pipeline import RetrievalPipeline
from veriforge.security.policies import ToolPolicy


@dataclass
class AgentContext:
    gateway: ModelGateway
    registry: PromptRegistry
    pipeline: RetrievalPipeline
    settings: Settings
    graph: GraphStore | None = None
    detector: ContradictionDetector | None = None
    tool_policy: ToolPolicy = field(default_factory=ToolPolicy)
    trace: Trace | None = None
    extra: dict[str, Any] = field(default_factory=dict)
