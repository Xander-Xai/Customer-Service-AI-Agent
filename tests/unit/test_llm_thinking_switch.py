"""Hybrid-thinking switch — contract tests.

Why this exists
---------------
SiliconFlow turns the Qwen3 family's thinking channel **ON by default**. The
measured consequences (2026-11-28 capability preflight against the live
provider) are:

* one customer-service completion took **30.97s** and **340** completion
  tokens with thinking on, versus **4.05s** and **20** tokens with thinking off;
* the whole answer arrives on ``delta.reasoning_content`` — the SSE path in
  ``llm/client.py`` yields only ``delta.content``, so the stream stays silent
  for the entire reasoning phase and ``finish_reason`` never arrives;
* the router's own timeout (``LLM_ROUTER_TIMEOUT``, default 4.0s) is shorter
  than a thinking-enabled call, so every routed request would fall back to
  ``general_inquiry`` with ``raw_llm_result="llm_error"``.

The switch is therefore **per model id**, never global: the provider rejects
``enable_thinking`` with HTTP 400 ("current model does not support parameter
`enable_thinking`") for ``Qwen/Qwen3-VL-8B-Instruct`` and for the Thinking
family, while it accepts it for ``Qwen/Qwen3-8B`` and
``XingChenAGI/Xing4.1-Preview``.
"""

from __future__ import annotations

import json
from typing import Any

import pytest
from langchain_core.messages import HumanMessage

from core.config import LLM_THINKING_DISABLED_MODELS
from llm.client import OpenAICompatibleClient

#: Models whose ids were verified against the live provider to **accept**
#: ``enable_thinking=false``.
PROVIDER_ACCEPTS: tuple[str, ...] = ("Qwen/Qwen3-8B", "XingChenAGI/Xing4.1-Preview")

#: Models whose ids were verified against the live provider to **reject** the
#: parameter with HTTP 400.
PROVIDER_REJECTS: tuple[str, ...] = (
    "Qwen/Qwen3-VL-8B-Instruct",
    "Qwen/Qwen3-VL-8B-Thinking",
)


class _FakeResponse:
    def __init__(self, payload: dict[str, Any]) -> None:
        self._payload = payload

    def raise_for_status(self) -> None:
        return None

    def json(self) -> dict[str, Any]:
        return self._payload


class _FakeStream:
    """Async context manager that yields one SSE frame and captures the payload."""

    def __init__(self, client: _FakeClient) -> None:
        self._client = client

    async def __aenter__(self) -> _FakeStream:
        return self

    async def __aexit__(self, *exc: Any) -> bool:
        return False

    def raise_for_status(self) -> None:
        return None

    async def aiter_lines(self):
        yield "data: " + json.dumps(
            {"choices": [{"delta": {"content": "ok"}, "finish_reason": "stop"}]}
        )
        yield "data: [DONE]"


class _FakeClient:
    """Captures the JSON payload of the last request."""

    def __init__(self) -> None:
        self.captured: dict[str, Any] | None = None

    async def post(self, url: str, *, json: dict[str, Any], **kwargs: Any) -> _FakeResponse:
        self.captured = json
        return _FakeResponse(
            {
                "choices": [
                    {
                        "message": {"content": "ok"},
                        "finish_reason": "stop",
                    }
                ],
                "usage": {"prompt_tokens": 1, "completion_tokens": 1, "total_tokens": 2},
            }
        )

    def stream(self, method: str, url: str, *, json: dict[str, Any], **kwargs: Any) -> _FakeStream:
        self.captured = json
        return _FakeStream(self)


def _client(model: str) -> OpenAICompatibleClient:
    return OpenAICompatibleClient(
        api_key="sk-placeholder-test-key-do-not-use",
        model=model,
        base_url="https://api.siliconflow.cn/v1",
    )


class TestThinkingParams:
    def test_listed_model_gets_the_switch(self):
        for model in PROVIDER_ACCEPTS:
            assert _client(model)._thinking_params() == {"enable_thinking": False}

    def test_unlisted_model_gets_nothing(self):
        for model in PROVIDER_REJECTS:
            assert _client(model)._thinking_params() == {}

    def test_unknown_model_gets_nothing(self):
        assert _client("some/unknown-model")._thinking_params() == {}


class TestDefaultConfiguration:
    def test_default_covers_the_provider_verified_models(self):
        assert set(LLM_THINKING_DISABLED_MODELS) == set(PROVIDER_ACCEPTS)

    def test_default_excludes_models_that_reject_the_parameter(self):
        for model in PROVIDER_REJECTS:
            assert model not in LLM_THINKING_DISABLED_MODELS, (
                f"{model} rejects enable_thinking with HTTP 400; sending it would "
                f"break every call to that model"
            )


class TestPayloadAssembly:
    @pytest.mark.asyncio
    async def test_invoke_payload_carries_the_switch(self, monkeypatch):
        fake = _FakeClient()

        async def _get_client(self):  # noqa: ANN001
            return fake

        monkeypatch.setattr(OpenAICompatibleClient, "_get_async_client", _get_client)
        client = _client("Qwen/Qwen3-8B")
        await client.async_invoke([HumanMessage(content="hi")])
        assert fake.captured is not None
        assert fake.captured["enable_thinking"] is False

    @pytest.mark.asyncio
    async def test_invoke_payload_omits_the_switch_for_rejecting_models(self, monkeypatch):
        fake = _FakeClient()

        async def _get_client(self):  # noqa: ANN001
            return fake

        monkeypatch.setattr(OpenAICompatibleClient, "_get_async_client", _get_client)
        client = _client("Qwen/Qwen3-VL-8B-Thinking")
        await client.async_invoke([HumanMessage(content="hi")])
        assert fake.captured is not None
        assert "enable_thinking" not in fake.captured

    @pytest.mark.asyncio
    async def test_stream_payload_carries_the_switch(self, monkeypatch):
        fake = _FakeClient()

        async def _get_client(self):  # noqa: ANN001
            return fake

        monkeypatch.setattr(OpenAICompatibleClient, "_get_async_client", _get_client)
        client = _client("Qwen/Qwen3-8B")
        chunks = [chunk async for chunk in client.async_invoke_stream([HumanMessage(content="hi")])]
        assert chunks == ["ok"]
        assert fake.captured is not None
        assert fake.captured["enable_thinking"] is False

    @pytest.mark.asyncio
    async def test_stream_payload_omits_the_switch_for_rejecting_models(self, monkeypatch):
        fake = _FakeClient()

        async def _get_client(self):  # noqa: ANN001
            return fake

        monkeypatch.setattr(OpenAICompatibleClient, "_get_async_client", _get_client)
        client = _client("Qwen/Qwen3-VL-8B-Thinking")
        _ = [chunk async for chunk in client.async_invoke_stream([HumanMessage(content="hi")])]
        assert fake.captured is not None
        assert "enable_thinking" not in fake.captured
