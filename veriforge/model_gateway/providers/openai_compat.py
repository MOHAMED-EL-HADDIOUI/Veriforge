"""OpenAI-compatible chat provider (works with OpenAI, Azure, vLLM, LiteLLM).

Production settings worth having (AI-3): retries with exponential backoff
that honors Retry-After on 408/429/5xx, an explicit max_tokens cap so a
runaway completion cannot blow the per-request cost budget, and token usage
echoed into the CompletionResult for the gateway's budget accounting.

Client errors (4xx other than 408/429) are never retried — retrying a 400
or 401 just delays the same failure.
"""

from __future__ import annotations

import time
from collections.abc import Iterator

import httpx

from veriforge.model_gateway.base import CompletionResult, EmbeddingProvider, ModelProvider

_RETRYABLE = {408, 429, 500, 502, 503, 504}


class _RetryNeeded(Exception):
    """Internal signal: this attempt failed transiently; sleep then try again."""

    def __init__(self, exc: Exception, delay: float) -> None:
        super().__init__(str(exc))
        self.exc = exc
        self.delay = delay


class OpenAICompatProvider(ModelProvider):
    name = "openai"
    stream_supported = True

    def __init__(
        self,
        api_key: str | None,
        base_url: str = "https://api.openai.com/v1",
        timeout: float = 60.0,
        max_retries: int = 1,
        max_tokens: int = 4096,
    ) -> None:
        # One internal retry (default): the gateway wraps every call in its
        # own retry loop, and nested defaults previously compounded to as
        # many as 12 HTTP attempts against a dead endpoint.
        self.api_key = api_key
        self.base_url = base_url.rstrip("/")
        self.timeout = timeout
        self.max_retries = max_retries
        self.max_tokens = max_tokens

    # -- public ---------------------------------------------------------------------
    def complete(self, model: str, prompt: str, system: str | None = None, temperature: float = 0.1) -> CompletionResult:
        headers = self._auth_headers()
        payload = {
            "model": model,
            "messages": self._messages(prompt, system),
            "temperature": temperature,
            "max_tokens": self.max_tokens,
        }

        last_exc: Exception | None = None
        for attempt in range(self.max_retries + 1):
            try:
                return self._post_chat(headers, payload, attempt)
            except _RetryNeeded as sig:
                last_exc = sig.exc
                time.sleep(sig.delay)
            except (httpx.HTTPError, KeyError, ValueError) as exc:
                if not self._retryable_error(exc):
                    raise
                last_exc = exc
                if attempt >= self.max_retries:
                    break
                time.sleep(self._backoff(attempt))
        raise last_exc  # type: ignore[misc]

    def stream(self, model: str, prompt: str, system: str | None = None, temperature: float = 0.1):
        """Yield content deltas from an SSE ``chat/completions`` stream.

        Single attempt by design: retrying after partial output would
        duplicate already-yielded text. Usage (when the endpoint honors
        ``stream_options.include_usage``) is attached to the final delta via
        attribute so callers *could* inspect it; the gateway accounts with
        estimates regardless.
        """
        headers = self._auth_headers()
        payload = {
            "model": model,
            "messages": self._messages(prompt, system),
            "temperature": temperature,
            "max_tokens": self.max_tokens,
            "stream": True,
            "stream_options": {"include_usage": True},
        }
        with httpx.stream(
            "POST", f"{self.base_url}/chat/completions",
            headers=headers, json=payload, timeout=self.timeout,
        ) as response:
            if response.status_code >= 400:
                response.read()
                raise httpx.HTTPStatusError(
                    f"streaming request failed with status {response.status_code}",
                    request=response.request, response=response,
                )
            yield from _iter_sse_deltas(response.iter_lines())

    # -- helpers --------------------------------------------------------------------
    def _post_chat(self, headers: dict, payload: dict, attempt: int) -> CompletionResult:
        """One attempt; returns the result or signals a retry/dead-end."""
        response = httpx.post(
            f"{self.base_url}/chat/completions",
            headers=headers,
            json=payload,
            timeout=self.timeout,
        )
        if response.status_code in _RETRYABLE and attempt < self.max_retries:
            retry_after = self._retry_after(response)
            delay = retry_after if retry_after is not None else self._backoff(attempt)
            raise _RetryNeeded(httpx.HTTPStatusError(
                f"retryable status {response.status_code}", request=response.request, response=response
            ), delay)
        response.raise_for_status()
        data = response.json()
        usage = data.get("usage", {})
        return CompletionResult(
            text=data["choices"][0]["message"]["content"],
            input_tokens=usage.get("prompt_tokens", 0),
            output_tokens=usage.get("completion_tokens", 0),
            status="success",
        )

    @staticmethod
    def _retryable_error(exc: Exception) -> bool:
        """Transport and parse errors retry; 4xx client errors do not (408/429 do)."""
        if isinstance(exc, httpx.HTTPStatusError):
            return exc.response.status_code in _RETRYABLE
        return True

    def _auth_headers(self) -> dict:
        headers = {"Content-Type": "application/json"}
        if self.api_key:
            headers["Authorization"] = f"Bearer {self.api_key}"
        return headers

    @staticmethod
    def _messages(prompt: str, system: str | None) -> list[dict]:
        messages = [{"role": "system", "content": system}] if system else []
        messages.append({"role": "user", "content": prompt})
        return messages

    @staticmethod
    def _backoff(attempt: int, base: float = 0.25, cap: float = 6.0) -> float:
        return min(cap, base * (2**attempt))

    @staticmethod
    def _retry_after(response: httpx.Response) -> float | None:
        """Retry-After seconds when present (0 means 'immediately' — not None)."""
        value = response.headers.get("Retry-After")
        if value is None:
            return None
        try:
            return min(6.0, float(value))
        except ValueError:
            return None


def _iter_sse_deltas(lines) -> Iterator[str]:
    """Parse an OpenAI SSE stream into content deltas (pure, unit-testable).

    Handles ``data: {...}`` frames, the ``[DONE]`` sentinel, multi-line
    framing artifacts and a terminal usage-only chunk (no choices).
    """
    import json

    for line in lines:
        line = line.strip()
        if not line or not line.startswith("data:"):
            continue
        data = line[len("data:"):].strip()
        if data == "[DONE]":
            return
        try:
            event = json.loads(data)
        except json.JSONDecodeError:
            continue
        for choice in event.get("choices") or []:
            delta = (choice.get("delta") or {}).get("content")
            if delta:
                yield delta


class OpenAICompatEmbedder(EmbeddingProvider):
    """Real semantic embeddings via an OpenAI-compatible /embeddings endpoint (AI-2).

    Retries transient failures the same way the chat path does so a flaky
    429/5xx doesn't silently demote retrieval to lexical matching.
    """

    name = "openai-embeddings"

    def __init__(
        self,
        model: str,
        api_key: str | None,
        base_url: str = "https://api.openai.com/v1",
        timeout: float = 60.0,
        max_retries: int = 3,
    ) -> None:
        self.model = model
        self.api_key = api_key
        self.base_url = base_url.rstrip("/")
        self.timeout = timeout
        self.max_retries = max_retries
        self.name = f"openai-embeddings:{model}"

    def embed(self, texts: list[str]) -> list[list[float]]:
        headers = {"Content-Type": "application/json"}
        if self.api_key:
            headers["Authorization"] = f"Bearer {self.api_key}"

        last_exc: Exception | None = None
        for attempt in range(self.max_retries + 1):
            try:
                response = httpx.post(
                    f"{self.base_url}/embeddings",
                    headers=headers,
                    json={"model": self.model, "input": texts},
                    timeout=self.timeout,
                )
                if response.status_code in _RETRYABLE and attempt < self.max_retries:
                    last_exc = httpx.HTTPStatusError(
                        f"retryable status {response.status_code}", request=response.request, response=response
                    )
                    time.sleep(self._backoff(attempt))
                    continue
                response.raise_for_status()
                data = response.json()
                ordered = sorted(data["data"], key=lambda d: d["index"])
                return [d["embedding"] for d in ordered]
            except (httpx.HTTPError, KeyError, ValueError) as exc:  # noqa: BLE001
                last_exc = exc
                if isinstance(exc, httpx.HTTPStatusError) and exc.response.status_code not in _RETRYABLE:
                    raise  # client error: retrying won't help
                if attempt >= self.max_retries:
                    break
                time.sleep(self._backoff(attempt))
        raise last_exc  # type: ignore[misc]

    @staticmethod
    def _backoff(attempt: int, base: float = 0.25, cap: float = 6.0) -> float:
        return min(cap, base * (2**attempt))
