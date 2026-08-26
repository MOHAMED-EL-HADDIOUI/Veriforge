"""Ollama local model provider.

Hardened per AI-3: transient-error retries with backoff, a num_ctx cap so
long prompts don't crash small-model contexts, and evaluated duration and
token counts surfaced to the gateway for budget/cost accounting.
"""

from __future__ import annotations

import json
import time
from collections.abc import Iterator

import httpx

from veriforge.model_gateway.base import CompletionResult, EmbeddingProvider, ModelProvider

_RETRYABLE = {408, 429, 500, 502, 503, 504}


class OllamaProvider(ModelProvider):
    name = "ollama"
    stream_supported = True

    def __init__(
        self,
        base_url: str = "http://localhost:11434",
        timeout: float = 120.0,
        max_retries: int = 1,
        num_ctx: int = 16384,
    ) -> None:
        # Single internal retry: the gateway owns the outer retry loop, so a
        # larger default here multiplied total attempts (see gateway.base).
        self.base_url = base_url.rstrip("/")
        self.timeout = timeout
        self.max_retries = max_retries
        self.num_ctx = num_ctx

    def complete(self, model: str, prompt: str, system: str | None = None, temperature: float = 0.1) -> CompletionResult:
        full_prompt = f"{system}\n\n{prompt}" if system else prompt
        payload = {
            "model": model,
            "prompt": full_prompt,
            "stream": False,
            "options": {"temperature": temperature, "num_ctx": self.num_ctx},
        }

        last_exc: Exception | None = None
        for attempt in range(self.max_retries + 1):
            try:
                response = httpx.post(f"{self.base_url}/api/generate", json=payload, timeout=self.timeout)
                if response.status_code in _RETRYABLE and attempt < self.max_retries:
                    last_exc = httpx.HTTPStatusError(
                        f"retryable status {response.status_code}", request=response.request, response=response
                    )
                    time.sleep(self._backoff(attempt))
                    continue
                response.raise_for_status()
                break
            except httpx.HTTPError as exc:  # noqa: BLE001 - retry transient errors
                last_exc = exc
                if attempt >= self.max_retries:
                    raise
                time.sleep(self._backoff(attempt))
        else:
            raise last_exc  # type: ignore[misc]

        data = response.json()
        # Ollama reports eval_count (generated tokens) and prompt_eval_count.
        output_tokens = int(data.get("eval_count", 0))
        input_tokens = int(data.get("prompt_eval_count", 0))
        return CompletionResult(
            text=data.get("response", ""),
            input_tokens=input_tokens,
            output_tokens=output_tokens,
            status="success",
        )

    def stream(self, model: str, prompt: str, system: str | None = None, temperature: float = 0.1):
        """Yield response deltas from Ollama's NDJSON streaming generate API.

        Single attempt by design: retrying after partial output would
        duplicate already-yielded text.
        """
        full_prompt = f"{system}\n\n{prompt}" if system else prompt
        payload = {
            "model": model,
            "prompt": full_prompt,
            "stream": True,
            "options": {"temperature": temperature, "num_ctx": self.num_ctx},
        }
        with httpx.stream(
            "POST", f"{self.base_url}/api/generate",
            json=payload, timeout=self.timeout,
        ) as response:
            if response.status_code >= 400:
                response.read()
                raise httpx.HTTPStatusError(
                    f"streaming request failed with status {response.status_code}",
                    request=response.request, response=response,
                )
            yield from _iter_ndjson_deltas(response.iter_lines())

    @staticmethod
    def _backoff(attempt: int, base: float = 0.5, cap: float = 4.0) -> float:
        return min(cap, base * (2**attempt))


def _iter_ndjson_deltas(lines) -> Iterator[str]:
    """Parse Ollama NDJSON stream lines into response deltas (pure, testable).

    Each line is a JSON object with a ``response`` delta; the final line sets
    ``done: true``. Malformed lines are skipped, not fatal.
    """
    for line in lines:
        line = line.strip()
        if not line:
            continue
        try:
            event = json.loads(line)
        except json.JSONDecodeError:
            continue
        delta = event.get("response")
        if delta:
            yield delta
        if event.get("done"):
            return


class OllamaEmbedder(EmbeddingProvider):
    """Real semantic embeddings via Ollama's /api/embeddings (AI-2)."""

    name = "ollama-embeddings"

    def __init__(self, model: str, base_url: str = "http://localhost:11434", timeout: float = 120.0, max_retries: int = 2) -> None:
        self.model = model
        self.base_url = base_url.rstrip("/")
        self.timeout = timeout
        self.max_retries = max_retries
        self.name = f"ollama-embeddings:{model}"

    def embed(self, texts: list[str]) -> list[list[float]]:
        vectors: list[list[float]] = []
        for text in texts:
            last_exc: Exception | None = None
            for attempt in range(self.max_retries + 1):
                try:
                    response = httpx.post(
                        f"{self.base_url}/api/embeddings",
                        json={"model": self.model, "prompt": text},
                        timeout=self.timeout,
                    )
                    if response.status_code in _RETRYABLE and attempt < self.max_retries:
                        last_exc = httpx.HTTPStatusError(
                            f"retryable status {response.status_code}", request=response.request, response=response
                        )
                        time.sleep(self._backoff(attempt))
                        continue
                    response.raise_for_status()
                    vectors.append(response.json()["embedding"])
                    break
                except (httpx.HTTPError, KeyError) as exc:  # noqa: BLE001
                    last_exc = exc
                    if attempt >= self.max_retries:
                        raise
                    time.sleep(self._backoff(attempt))
            else:
                raise last_exc  # type: ignore[misc]
        return vectors

    @staticmethod
    def _backoff(attempt: int, base: float = 0.5, cap: float = 4.0) -> float:
        return min(cap, base * (2**attempt))
