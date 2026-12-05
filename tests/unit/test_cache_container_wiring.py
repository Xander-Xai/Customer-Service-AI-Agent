"""The full cache must actually replace the bootstrap cache.

P014 exposed a deeper wiring defect: ``ServiceContainer.__init__`` installed a
default ``ResponseCache()`` (L3 fallback enabled), then ``_init_cache`` returned
early because ``cache is not None``. The configured L1/L2 backends were never
wired and ``CACHE_FALLBACK_ENABLED=false`` was ignored.
"""

from __future__ import annotations

import asyncio

import pytest

pytestmark = pytest.mark.unit


def test_bootstrap_cache_uses_the_configured_fallback_default(monkeypatch):
    from core import config
    from core.container import ServiceContainer

    monkeypatch.setattr(config, "CACHE_FALLBACK_ENABLED", False)
    container = ServiceContainer()
    assert container.cache._fallback_enabled is False


def test_init_cache_replaces_the_bootstrap_instance(monkeypatch):
    from cache import response_cache
    from core.container import ServiceContainer

    calls: dict[str, object] = {}

    class FakeCache:
        def __init__(self, **kwargs):
            calls.update(kwargs)

    monkeypatch.setattr(response_cache, "ResponseCache", FakeCache)
    container = object.__new__(ServiceContainer)
    container.cache = object()
    container._cache_full = False
    container.knowledge_base = None
    container.embedding_model = None
    container._create_redis_client = lambda: None

    asyncio.run(container._init_cache())

    assert isinstance(container.cache, FakeCache)
    assert container._cache_full is True
    assert calls["fallback_enabled"] is False
    task = container._cache_cleanup_task
    task.cancel()
