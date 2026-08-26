"""Production-path provider tests (S-6): retries, ordering, degraded fallback.

All network is faked — the real httpx.post is monkeypatched per provider
module, so these run offline alongside the rest of the suite. They pin the
behaviors the audit promised: transient 408/429/5xx are retried with
backoff (Retry-After honored), embedding responses are re-ordered by index,
exhausted retries raise loudly, and the gateway's fallback is *flagged*
degraded rather than presented as a success (S-3).
"""

from __future__ import annotations

import httpx
import pytest

from veriforge.model_gateway.base import ModelGateway
from veriforge.model_gateway.providers import ollama, openai_compat
from veriforge.model_gateway.providers.mock import MockEmbedder, MockProvider

_URL = "http://fake.local/v1/chat/completions"
_REQ = httpx.Request("POST", _URL)


class FakeResponse:
    """A minimal httpx.Response stand-in with a real .request for errors."""

    def __init__(self, status_code: int, payload: dict | None = None, headers: dict | None = None) -> None:
        self.status_code = status_code
        self._payload = payload or {}
        self.headers = headers or {}
        self.request = _REQ

    def json(self) -> dict:
        return self._payload

    def raise_for_status(self) -> None:
        if self.status_code >= 400:
            raise httpx.HTTPStatusError(f"{self.status_code}", request=self.request, response=self)


class _ScriptedPost:
    """Replays canned responses (or exceptions) to each httpx.post call."""

    def __init__(self, events: list) -> None:
        self.events = list(events)
        self.calls: list[dict] = []

    def __call__(self, url: str, **kwargs) -> FakeResponse:
        self.calls.append({"url": url, **kwargs})
        event = self.events.pop(0)
        if isinstance(event, Exception):
            raise event
        return event


@pytest.fixture()
def sleeps(monkeypatch):
    """No-op time.sleep that records delays, so backoff ordering is assertable."""
    recorded: list[float] = []

    def fake_sleep(delay):
        recorded.append(float(delay))

    monkeypatch.setattr(openai_compat.time, "sleep", fake_sleep)
    monkeypatch.setattr(ollama.time, "sleep", fake_sleep)
    return recorded


def _chat_ok(text: str = "hello") -> FakeResponse:
    return FakeResponse(200, {
        "choices": [{"message": {"content": text}}],
        "usage": {"prompt_tokens": 11, "completion_tokens": 7},
    })


def _embed_ok(vectors: list[tuple[int, list[float]]]) -> FakeResponse:
    # `data` deliberately returned in reverse index order; the provider's
    # index-based sort must restore it — a stable no-op would fail this test.
    return FakeResponse(200, {"data": [{"index": i, "embedding": v} for i, v in reversed(vectors)]})


# -- OpenAI-compatible chat ---------------------------------------------------------
def test_openai_retries_on_429_and_recovers(sleeps, monkeypatch):
    post = _ScriptedPost([FakeResponse(429, headers={"Retry-After": "0"}), _chat_ok("ok")])
    monkeypatch.setattr(openai_compat.httpx, "post", post)

    provider = openai_compat.OpenAICompatProvider(api_key="uk_test", max_retries=2)
    result = provider.complete("gpt-x", "hi", system="sys")

    assert result.text == "ok"
    assert result.input_tokens == 11 and result.output_tokens == 7
    assert post.calls[0]["headers"]["Authorization"] == "Bearer uk_test"
    # Retry-After=0 honored: the recorded delay is exactly 0.0, not a backoff.
    assert sleeps == [0.0]


def test_openai_retries_on_transport_error_then_raises(sleeps, monkeypatch):
    outages = [httpx.ConnectError("simulated outage", request=_REQ)] * 3
    post = _ScriptedPost([*outages, _chat_ok()])  # 3 failures > max_retries=2
    monkeypatch.setattr(openai_compat.httpx, "post", post)

    provider = openai_compat.OpenAICompatProvider(api_key=None, max_retries=2)
    with pytest.raises(httpx.ConnectError):
        provider.complete("gpt-x", "hi")
    assert len(post.calls) == 3  # initial attempt + 2 retries
    assert sleeps == [0.25, 0.5]  # exponential backoff between attempts


def test_openai_does_not_retry_client_errors(sleeps, monkeypatch):
    post = _ScriptedPost([FakeResponse(400, {"error": "bad request"})])
    monkeypatch.setattr(openai_compat.httpx, "post", post)

    provider = openai_compat.OpenAICompatProvider(api_key=None, max_retries=3)
    with pytest.raises(httpx.HTTPStatusError):
        provider.complete("gpt-x", "hi")
    assert len(post.calls) == 1  # 400 is not retryable
    assert sleeps == []


def test_openai_sends_max_tokens_cap(sleeps, monkeypatch):
    post = _ScriptedPost([_chat_ok()])
    monkeypatch.setattr(openai_compat.httpx, "post", post)

    provider = openai_compat.OpenAICompatProvider(api_key=None, max_tokens=512)
    provider.complete("gpt-x", "hi")
    assert post.calls[0]["json"]["max_tokens"] == 512


# -- OpenAI-compatible embedder ------------------------------------------------------
def test_openai_embedder_reorders_by_index(sleeps, monkeypatch):
    vectors = [(0, [1.0, 0.0]), (1, [0.0, 1.0]), (2, [0.5, 0.5])]
    post = _ScriptedPost([_embed_ok(vectors)])
    monkeypatch.setattr(openai_compat.httpx, "post", post)

    embedder = openai_compat.OpenAICompatEmbedder(model="text-3", api_key="uk_test")
    result = embedder.embed(["a", "b", "c"])

    assert result == [[1.0, 0.0], [0.0, 1.0], [0.5, 0.5]]
    assert post.calls[0]["json"]["input"] == ["a", "b", "c"]


def test_openai_embedder_retries_then_raises(sleeps, monkeypatch):
    post = _ScriptedPost([
        FakeResponse(503, headers={}),
        FakeResponse(503, headers={}),
    ])
    monkeypatch.setattr(openai_compat.httpx, "post", post)

    embedder = openai_compat.OpenAICompatEmbedder(model="text-3", api_key=None, max_retries=1)
    with pytest.raises(httpx.HTTPStatusError):
        embedder.embed(["a"])
    assert len(post.calls) == 2


# -- Ollama ---------------------------------------------------------------------------
def test_ollama_retries_then_succeeds(sleeps, monkeypatch):
    ok = FakeResponse(200, {
        "response": "local answer",
        "eval_count": 13,
        "prompt_eval_count": 29,
    })
    post = _ScriptedPost([FakeResponse(502, headers={}), ok])
    monkeypatch.setattr(ollama.httpx, "post", post)

    provider = ollama.OllamaProvider(max_retries=2)
    result = provider.complete("llama3", "hi", system="be terse")

    assert result.text == "local answer"
    assert (result.input_tokens, result.output_tokens) == (29, 13)
    # system prompt is folded into the payload's prompt field
    assert post.calls[0]["json"]["prompt"].startswith("be terse")
    # num_ctx cap is always present (AI-3)
    assert post.calls[0]["json"]["options"]["num_ctx"] == provider.num_ctx
    assert sleeps == [0.5]


def test_ollama_exhausts_retries_and_raises(sleeps, monkeypatch):
    outages = [FakeResponse(500, headers={})] * 3
    post = _ScriptedPost([*outages, FakeResponse(200, {"response": "never"})])
    monkeypatch.setattr(ollama.httpx, "post", post)

    provider = ollama.OllamaProvider(max_retries=2)
    with pytest.raises(httpx.HTTPStatusError):
        provider.complete("llama3", "hi")
    assert len(post.calls) == 3
    assert sleeps == [0.5, 1.0]


def test_ollama_embedder_retries_per_text(sleeps, monkeypatch):
    events = [
        FakeResponse(503, headers={}),  # first text fails once
        FakeResponse(200, {"embedding": [1.0]}),
        FakeResponse(200, {"embedding": [2.0]}),  # second text succeeds first try
    ]
    post = _ScriptedPost(events)
    monkeypatch.setattr(ollama.httpx, "post", post)

    embedder = ollama.OllamaEmbedder(model="nomic-embed", max_retries=2)
    vectors = embedder.embed(["a", "b"])

    assert vectors == [[1.0], [2.0]]
    assert len(post.calls) == 3


# -- model gateway: fail_first + degraded fallback (S-3) -------------------------------
class AlwaysDead:
    """A provider that raises on every call."""

    name = "dead-provider"

    def complete(self, model, prompt, system=None, temperature=0.1):
        raise ConnectionError("provider outage")


def test_gateway_recovers_from_transient_failures():
    gateway = ModelGateway(
        provider=MockProvider(fail_first=2),
        fast_model="mock-fast",
        strong_model="mock-strong",
        max_retries=2,
    )
    result = gateway.call("plan", "TASK: plan\nQUESTION: hi\n")
    assert result.status == "success"
    assert result.provider == "mock"
    # Both failed attempts happened before the succeeding one.
    assert gateway.provider._calls == 3  # noqa: SLF001 - exercising the injected failure


def test_gateway_fallback_is_flagged_degraded_never_success():
    """S-3: an outage may hand work to the mock, but never silently."""
    gateway = ModelGateway(
        provider=AlwaysDead(),
        fallback_provider=MockProvider(),
        fast_model="mock-fast",
        strong_model="mock-strong",
        max_retries=1,
    )
    result = gateway.call("classify", "TASK: classify\nQUESTION: hi\n", expect_json=True)

    assert result.status == "degraded"
    assert result.provider == "mock"
    # The degraded result must never be mistaken for verified output.
    assert result.structured is not None


def test_gateway_double_failure_reports_error_status():
    gateway = ModelGateway(
        provider=AlwaysDead(),
        fallback_provider=AlwaysDead(),
        fast_model="mock-fast",
        strong_model="mock-strong",
        max_retries=1,
    )
    result = gateway.call("classify", "TASK: classify\nQUESTION: hi\n")
    assert result.status == "error"
    assert "fallback also failed" in result.text


def test_build_gateway_gives_non_mock_providers_a_mock_fallback():
    from veriforge.core.config import ModelGatewayConfig
    from veriforge.model_gateway.factory import build_gateway

    gw_openai = build_gateway(ModelGatewayConfig(provider="openai", api_key="sk-test"))
    assert isinstance(gw_openai.provider, openai_compat.OpenAICompatProvider)
    assert isinstance(gw_openai.fallback_provider, MockProvider)

    gw_mock = build_gateway(ModelGatewayConfig(provider="mock"))
    assert gw_mock.fallback_provider is None


def test_build_embedder_selection_by_provider():
    from veriforge.core.config import ModelGatewayConfig
    from veriforge.model_gateway.factory import build_embedder

    embedder = build_embedder(ModelGatewayConfig(provider="openai", api_key="sk-test"))
    assert isinstance(embedder, openai_compat.OpenAICompatEmbedder)

    embedder = build_embedder(ModelGatewayConfig(provider="ollama", base_url="http://localhost:11434"))
    assert isinstance(embedder, ollama.OllamaEmbedder)

    # No key for openai ⇒ deterministic hashing embedder (documented in factory).
    embedder = build_embedder(ModelGatewayConfig(provider="openai", api_key=None))
    assert isinstance(embedder, MockEmbedder)
    assert embedder.name == "bge-m3"


# ---------------------------------------------------------------------------
# Streaming: SSE / NDJSON parsers + gateway.stream accounting
# ---------------------------------------------------------------------------

from veriforge.model_gateway.base import BudgetConfig, BudgetExceededError, BudgetState  # noqa: E402
from veriforge.model_gateway.providers.ollama import _iter_ndjson_deltas  # noqa: E402
from veriforge.model_gateway.providers.openai_compat import _iter_sse_deltas  # noqa: E402


def test_sse_parser_yields_content_deltas_and_stops_at_done():
    lines = [
        'data: {"choices": [{"delta": {"role": "assistant"}}]}',
        "",
        'data: {"choices": [{"delta": {"content": "Hello"}}]}',
        "data: {\"choices\": [{\"delta\": {\"content\": \" world\"}}]}",
        ": keep-alive comment",
        'data: {"choices": [], "usage": {"prompt_tokens": 3}}',
        "data: [DONE]",
        'data: {"choices": [{"delta": {"content": "AFTER DONE"}}]}',
    ]
    assert list(_iter_sse_deltas(lines)) == ["Hello", " world"]


def test_sse_parser_skips_malformed_frames():
    lines = ['data: not-json', 'data: {"choices": [{"delta": {"content": "ok"}}]}']
    assert list(_iter_sse_deltas(lines)) == ["ok"]


def test_ndjson_parser_yields_deltas_until_done():
    lines = [
        '{"response": "Hel"}',
        "",
        '{"response": "lo"}',
        '{"response": "!", "done": true}',
        '{"response": "AFTER"}',
    ]
    assert list(_iter_ndjson_deltas(lines)) == ["Hel", "lo", "!"]


def test_ndjson_parser_skips_malformed_lines():
    lines = ['not-json', '{"response": "ok"}']
    assert list(_iter_ndjson_deltas(lines)) == ["ok"]


def test_gateway_stream_matches_complete_and_records_usage():
    gateway = ModelGateway(MockProvider(), "mock-fast", "mock-strong")
    deltas = list(gateway.stream("report", "TASK: report\nDRAFT:\nhi"))
    assert "".join(deltas) == '{"final": "hi"}'
    assert gateway.budget_state.model_calls == 1
    assert gateway.budget_state.total_tokens > 0


def test_gateway_stream_preflight_rejects_oversized_prompt():
    gateway = ModelGateway(
        MockProvider(), "mock-fast", "mock-strong",
        budget=BudgetConfig(max_total_tokens=10),
    )
    state = BudgetState()
    with pytest.raises(BudgetExceededError):
        list(gateway.stream("report", "x" * 5000, budget_state=state))


def test_provider_without_native_stream_falls_back_to_single_delta():
    class _NoStreamProvider(MockProvider):
        stream_supported = False

    gateway = ModelGateway(_NoStreamProvider(), "mock-fast", "mock-strong")
    assert list(gateway.stream("report", "TASK: report\nDRAFT:\nx")) == ['{"final": "x"}']
