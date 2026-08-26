"""Model gateway base interfaces (spec §7.7).

The gateway provides one interface over hosted and local models with retry,
budget enforcement, structured-output validation, cost estimation and trace
recording. Providers: ``mock`` (deterministic, offline), ``openai``
(OpenAI-compatible HTTP), ``ollama`` (local).
"""

from __future__ import annotations

import json
import time
from abc import ABC, abstractmethod
from collections.abc import Iterator
from typing import Any

from pydantic import BaseModel

from veriforge.core.config import BudgetConfig
from veriforge.observability.cost import BudgetState, estimate_cost
from veriforge.observability.tracing import Trace


class BudgetExceededError(RuntimeError):
    """Raised when a request-level budget is exhausted (spec §12.2)."""


class CompletionResult(BaseModel):
    text: str = ""
    structured: dict[str, Any] | None = None
    model: str = ""
    provider: str = ""
    input_tokens: int = 0
    output_tokens: int = 0
    latency_ms: float = 0.0
    estimated_cost_usd: float = 0.0
    status: str = "success"


class ModelProvider(ABC):
    """A single backend (hosted or local)."""

    name = "abstract"
    stream_supported: bool = False

    @abstractmethod
    def complete(self, model: str, prompt: str, system: str | None = None, temperature: float = 0.1) -> CompletionResult: ...

    def stream(self, model: str, prompt: str, system: str | None = None, temperature: float = 0.1) -> Iterator[str]:
        """Yield text deltas for one completion.

        Default implementation delegates to :meth:`complete` and yields the
        whole text as a single delta; providers with real streaming APIs
        override this (and set ``stream_supported``).
        """
        yield self.complete(model, prompt, system=system, temperature=temperature).text

    def complete_json(self, model: str, prompt: str, system: str | None = None) -> dict[str, Any]:
        result = self.complete(model, prompt, system=system, temperature=0.0)
        return _extract_json(result.text)


class EmbeddingProvider(ABC):
    name = "abstract"

    @abstractmethod
    def embed(self, texts: list[str]) -> list[list[float]]: ...

    def embed_one(self, text: str) -> list[float]:
        return self.embed([text])[0]


def _approx_tokens(text: str) -> int:
    """Cheap deterministic token estimate (~4 chars/token)."""
    return max(1, len(text) // 4)


def _extract_json(text: str) -> dict[str, Any]:
    """Best-effort JSON extraction from model output."""
    text = text.strip()
    if text.startswith("```"):
        lines = text.splitlines()
        if lines[0].startswith("```"):
            lines = lines[1:]
        if lines and lines[-1].strip() == "```":
            lines = lines[:-1]
        text = "\n".join(lines).strip()
    try:
        return json.loads(text)
    except json.JSONDecodeError:
        start = text.find("{")
        end = text.rfind("}")
        if start != -1 and end > start:
            try:
                return json.loads(text[start : end + 1])
            except json.JSONDecodeError:
                pass
    return {"raw": text}


class ModelGateway:
    """Routes tasks to providers, enforces budgets, records usage.

    The gateway is the *only* path to a model in VeriForge: every agent goes
    through :meth:`call`, which guarantees budget accounting, trace spans and
    cost estimation for every request.
    """

    def __init__(
        self,
        provider: ModelProvider,
        fast_model: str,
        strong_model: str,
        budget: BudgetConfig | None = None,
        max_retries: int = 2,
        fallback_provider: ModelProvider | None = None,
    ) -> None:
        self.provider = provider
        self.fallback_provider = fallback_provider
        self.fast_model = fast_model
        self.strong_model = strong_model
        self.budget = budget
        self.max_retries = max_retries
        self.budget_state = BudgetState()

    # -- model selection -------------------------------------------------------
    def select_model(self, model_class: str) -> str:
        """Map a routing class to a concrete model name (spec §7.7)."""
        return self.strong_model if model_class in ("strong", "reasoning") else self.fast_model

    # -- budget enforcement ----------------------------------------------------
    def reset_budget(self) -> None:
        """Start a fresh per-request budget window (spec §12.2).

        Deprecated-shim: new code threads a per-request ``BudgetState``
        through :meth:`call` instead, so concurrent investigations keep
        separate counters on a globally shared gateway.
        """
        self.budget_state = BudgetState()

    def new_request_budget(self) -> BudgetState:
        """Create an isolated budget for one investigation/eval request."""
        return BudgetState()

    def _check_budget(self, budget_state: BudgetState | None) -> None:
        if self.budget is None:
            return
        violations = budget_state.exceeded(self.budget) if budget_state else []
        if violations:
            raise BudgetExceededError("; ".join(violations))

    def _check_prompt_fits(
        self,
        model: str,
        prompt: str,
        system: str | None,
        budget_state: BudgetState | None,
    ) -> None:
        """Refuse prompts that alone would exhaust the remaining token budget.

        Without this pre-flight check one oversized prompt blows through
        ``max_total_tokens`` before any post-call accounting can react.
        """
        if self.budget is None or budget_state is None:
            return
        remaining = self.budget.max_total_tokens - budget_state.total_tokens
        estimated = _approx_tokens(prompt + (system or ""))
        if estimated > remaining:
            raise BudgetExceededError(
                f"prompt for {model!r} needs ~{estimated} tokens but only "
                f"{max(0, remaining)} remain in this request's token budget"
            )

    # -- completion ------------------------------------------------------------
    def call(
        self,
        task: str,
        prompt: str,
        *,
        model_class: str = "fast",
        system: str | None = None,
        expect_json: bool = False,
        trace: Trace | None = None,
        attributes: dict[str, Any] | None = None,
        budget_state: BudgetState | None = None,
    ) -> CompletionResult:
        """Execute one model call with retry, fallback, budget and tracing.

        ``budget_state`` scopes budget accounting to the caller's request;
        callers that omit it share the gateway-wide counter (test/legacy use).
        """
        self._check_budget(budget_state)
        model = self.select_model(model_class)
        self._check_prompt_fits(model, prompt, system, budget_state)
        started = time.perf_counter()
        fallback_error: Exception | None = None
        try:
            result = self._call_with_retry(model, prompt, system=system)
            if not result.provider:
                result.provider = self.provider.name
        except Exception as exc:
            fallback_error = exc
            if self.fallback_provider is None:
                raise
            # S-3: primary failed and a fallback (often the deterministic mock)
            # stood in. Never present that as a silent success — flag it degraded.
            result = self._fallback(model, prompt, system, exc)

        elapsed = (time.perf_counter() - started) * 1000
        result.latency_ms = round(elapsed, 2)
        result.model = model
        if not result.input_tokens:
            result.input_tokens = _approx_tokens(prompt + (system or ""))
        if not result.output_tokens:
            result.output_tokens = _approx_tokens(result.text)
        result.estimated_cost_usd = estimate_cost(model, result.input_tokens, result.output_tokens)
        if budget_state is not None:
            budget_state.record_call(model, result.input_tokens, result.output_tokens, result.latency_ms)
        # Shared counter is best-effort usage accounting for callers without a budget_state.
        self.budget_state.record_call(model, result.input_tokens, result.output_tokens)

        if expect_json and result.structured is None:
            result.structured = _extract_json(result.text)

        if trace is not None:
            attrs = {
                "task": task,
                "model": model,
                "provider": result.provider,
                "input_tokens": result.input_tokens,
                "output_tokens": result.output_tokens,
                "estimated_cost_usd": result.estimated_cost_usd,
                "latency_ms": result.latency_ms,
                "status": result.status,
            }
            if fallback_error is not None:
                attrs["fallback"] = result.provider
                attrs["fallback_reason"] = str(fallback_error)
            if attributes:
                attrs.update(attributes)
            span = trace.start_span(f"model:{task}", kind="model", **attrs)
            trace.end_span(span, status=result.status)

        self._check_budget(budget_state)
        return result

    def stream(
        self,
        task: str,
        prompt: str,
        *,
        model_class: str = "fast",
        system: str | None = None,
        trace: Trace | None = None,
        attributes: dict[str, Any] | None = None,
        budget_state: BudgetState | None = None,
    ) -> Iterator[str]:
        """Yield text deltas for one completion with full accounting at the end.

        Streaming has no mid-flight retry or fallback (re-emitting partial
        output would duplicate text), so transient provider errors surface to
        the caller. Usage, cost and the trace span are recorded once when the
        stream finishes, exactly as :meth:`call` would.
        """
        self._check_budget(budget_state)
        model = self.select_model(model_class)
        self._check_prompt_fits(model, prompt, system, budget_state)
        started = time.perf_counter()
        chunks: list[str] = []
        outcome = "success"
        try:
            for delta in self.provider.stream(model, prompt, system=system):
                if delta:
                    chunks.append(delta)
                    yield delta
        except Exception:
            outcome = "error"
            raise
        except GeneratorExit:
            outcome = "aborted"
            raise
        finally:
            elapsed_ms = round((time.perf_counter() - started) * 1000, 2)
            text = "".join(chunks)
            input_tokens = _approx_tokens(prompt + (system or ""))
            output_tokens = _approx_tokens(text)
            estimated_cost = estimate_cost(model, input_tokens, output_tokens)
            if budget_state is not None:
                budget_state.record_call(model, input_tokens, output_tokens, elapsed_ms)
            self.budget_state.record_call(model, input_tokens, output_tokens)
            if trace is not None:
                attrs = {
                    "task": task,
                    "model": model,
                    "provider": self.provider.name,
                    "input_tokens": input_tokens,
                    "output_tokens": output_tokens,
                    "estimated_cost_usd": estimated_cost,
                    "latency_ms": elapsed_ms,
                    "status": outcome,
                }
                if attributes:
                    attrs.update(attributes)
                span = trace.start_span(f"model:{task}", kind="model", **attrs)
                trace.end_span(span, status=outcome)
            if outcome == "success":
                self._check_budget(budget_state)

    def _fallback(self, model: str, prompt: str, system: str | None, error: Exception) -> CompletionResult:
        """Run the fallback provider and mark the result as degraded, never success."""
        try:
            result = self.fallback_provider.complete(model, prompt, system=system)
        except Exception as exc2:  # noqa: BLE001 - keep response useful, don't crash caller
            return CompletionResult(
                text=f"[model call failed after retries and fallback: {error}; fallback also failed: {exc2}]",
                status="error",
                model=model,
                provider=self.fallback_provider.name,
            )
        result.status = "degraded"
        if not result.provider:
            result.provider = self.fallback_provider.name
        return result

    def _call_with_retry(self, model: str, prompt: str, system: str | None) -> CompletionResult:
        import random

        last_error: Exception | None = None
        for attempt in range(self.max_retries + 1):
            try:
                return self.provider.complete(model, prompt, system=system)
            except Exception as exc:  # noqa: BLE001 - retry across attempts
                last_error = exc
                backoff = min(0.05 * (2**attempt), 0.4)
                time.sleep(backoff * (0.5 + random.random() / 2))
        raise last_error
