"""LLM HTTP transport policy — contract tests.

The repository refuses **ambient** proxies: every outbound client is created
with ``trust_env=False`` so a machine-level ``HTTP_PROXY`` can never silently
intercept provider traffic. That default is preserved and is asserted here.

The opt-in escape hatch (``LLM_HTTPX_TRUST_ENV=true``) exists because some
deployment environments mandate a proxy for outbound HTTPS — there a direct
connection cannot be established at all and every provider call fails with a
connect timeout. The switch is explicit and auditable; it is not the default.
"""

from __future__ import annotations

import httpx
import pytest

from core.config import LLM_HTTPX_TRUST_ENV
from llm.client import OpenAICompatibleClient


class TestDefaultPolicy:
    def test_declared_default_is_direct_connection(self):
        """The shipped default must stay "no ambient proxy".

        This asserts the **declared** default in ``core/config.py`` rather than
        the runtime value: an operator environment may set
        ``LLM_HTTPX_TRUST_ENV=true`` in its (git-ignored) ``.env``, and that
        must not make the repository default look different from what it is.
        """
        from pathlib import Path

        source = (Path(__file__).resolve().parents[2] / "core" / "config.py").read_text(
            encoding="utf-8"
        )
        assert 'os.getenv("LLM_HTTPX_TRUST_ENV", "false")' in source, (
            "LLM_HTTPX_TRUST_ENV must default to false: a machine-level HTTP_PROXY "
            "must never silently intercept provider traffic"
        )

    def test_the_switch_is_a_boolean(self):
        assert isinstance(LLM_HTTPX_TRUST_ENV, bool)


class TestPoolConstruction:
    @pytest.mark.asyncio
    async def test_pool_uses_the_configured_trust_env(self, monkeypatch):
        captured: dict[str, object] = {}

        original = httpx.AsyncClient

        def _spy(*args, **kwargs):
            captured.update(kwargs)
            return original(*args, **kwargs)

        monkeypatch.setattr(httpx, "AsyncClient", _spy)
        OpenAICompatibleClient._client_pools.clear()

        client = OpenAICompatibleClient(
            api_key="sk-placeholder-test-key-do-not-use",
            model="Qwen/Qwen3-8B",
            base_url="https://api.siliconflow.cn/v1",
        )
        await client._get_async_client()
        OpenAICompatibleClient._client_pools.clear()

        assert "trust_env" in captured, "the pool must state its proxy policy explicitly"
        assert captured["trust_env"] is LLM_HTTPX_TRUST_ENV
