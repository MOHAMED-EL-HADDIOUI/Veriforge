"""Gateway factory: build a configured gateway + embedder from settings."""

from __future__ import annotations

from veriforge.core.config import BudgetConfig, ModelGatewayConfig
from veriforge.model_gateway.base import EmbeddingProvider, ModelGateway, ModelProvider
from veriforge.model_gateway.providers.mock import MockEmbedder, MockProvider
from veriforge.model_gateway.providers.ollama import OllamaProvider
from veriforge.model_gateway.providers.openai_compat import OpenAICompatProvider


def _build_provider(config: ModelGatewayConfig) -> ModelProvider:
    if config.provider == "openai":
        return OpenAICompatProvider(api_key=config.api_key, base_url=config.base_url or "https://api.openai.com/v1")
    if config.provider == "ollama":
        return OllamaProvider(base_url=config.base_url or "http://localhost:11434")
    return MockProvider()


def build_gateway(config: ModelGatewayConfig, budget: BudgetConfig | None = None) -> ModelGateway:
    provider = _build_provider(config)
    # Mock provider keeps a deterministic fallback regardless of config.
    fallback = MockProvider() if not isinstance(provider, MockProvider) else None
    return ModelGateway(
        provider=provider,
        fallback_provider=fallback,
        fast_model=config.fast_model,
        strong_model=config.strong_model,
        budget=budget,
    )


def build_embedder(config: ModelGatewayConfig) -> EmbeddingProvider:
    """Pick an embedding backend from the gateway config (AI-2).

    The ``embedding_model`` knob is no longer dead: a hosted or local
    provider with reachable credentials gets a real embedding backend; every
    other configuration falls back to the deterministic hashing embedder so
    offline mode stays dependency-free and reproducible. The chosen model name
    is recorded on the returned provider for observability.
    """
    model = config.embedding_model
    if config.provider == "openai" and config.api_key:
        from veriforge.model_gateway.providers.openai_compat import OpenAICompatEmbedder

        return OpenAICompatEmbedder(
            model=model,
            api_key=config.api_key,
            base_url=config.base_url or "https://api.openai.com/v1",
        )
    if config.provider == "ollama":
        from veriforge.model_gateway.providers.ollama import OllamaEmbedder

        return OllamaEmbedder(model=model, base_url=config.base_url or "http://localhost:11434")
    # Deterministic hashing embedder: dependency-free, offline, stable.
    return MockEmbedder(name=model)
