"""L3-04 regression tests: bounded L3 cache, streaming optimizer, bounded blackboard."""

from __future__ import annotations

import pytest

import core.tool_result_optimizer as optimizer_module
from cache.cache_policy import (
    CachePolicy,
    CacheScope,
    CacheSensitivity,
    resolve_cache_policy,
)
from cache.response_cache import ResponseCache
from core.shared_blackboard import SharedBlackboard


def test_l3_eviction_keeps_cache_and_order_strictly_bounded():
    cache = ResponseCache(fallback_enabled=True, l1_max=10)
    assert cache._l3_max_size == 10

    for i in range(10):
        cache.put(f"uniq{i}key", f"response-{i}", {"intent_type": "knowledge_qa"})

    for i in range(5):
        cache.invalidate(f"uniq{i}key")

    expired_policy = resolve_cache_policy("knowledge_qa")
    expired_policy = CachePolicy(
        cacheable=True,
        scope=CacheScope.SHARED,
        ttl=0,
        sensitivity=CacheSensitivity.PUBLIC,
        version=cache._version,
    )
    assert expired_policy.ttl == 0
    for i in range(3):
        cache.put(f"expire{i}key", "expired", policy=expired_policy)
    for i in range(3):
        assert cache.get(f"expire{i}key") is None

    for i in range(10):
        cache.put(f"extra{i}key", f"extra-{i}", {"intent_type": "knowledge_qa"})

    assert len(cache._l3_cache) <= 10
    assert len(cache._l3_order) == len(set(cache._l3_order))
    assert set(cache._l3_order) == set(cache._l3_cache.keys())


class _ScanCountingRedis:
    def __init__(self):
        self.set_calls = 0
        self.scan_calls = 0

    def setex(self, key, ttl, value):  # noqa: ARG002
        self.set_calls += 1

    def scan_iter(self, pattern, count=100):  # noqa: ARG002
        self.scan_calls += 1
        return iter(())


def test_set_does_not_scan_redis_on_every_write():
    redis = _ScanCountingRedis()
    cache = ResponseCache(redis_client=redis, fallback_enabled=False)

    for i in range(5):
        cache.put(f"write{i}key", f"value-{i}", {"intent_type": "knowledge_qa"})

    assert redis.set_calls == 5
    assert redis.scan_calls < 5
    assert redis.scan_calls <= 1


def test_fit_structured_list_uses_far_fewer_than_n_serializations(monkeypatch):
    items = [{"id": i, "payload": "x" * 20} for i in range(200)]
    policy = optimizer_module.ToolResultPolicy(max_tokens=100)
    original = optimizer_module._json_content
    calls = []

    def counting_json_content(value):
        calls.append(value)
        return original(value)

    monkeypatch.setattr(optimizer_module, "_json_content", counting_json_content)

    result, truncated = optimizer_module._fit_structured(items, policy)

    assert truncated is True
    assert isinstance(result, list)
    assert 0 < len(result) < len(items)
    assert optimizer_module._count_tokens(original(result)) <= policy.max_tokens
    assert len(calls) <= 20


def test_fit_structured_dict_uses_binary_search_and_per_key_sizes(monkeypatch):
    record = {f"field{i}": "x" * 20 for i in range(200)}
    policy = optimizer_module.ToolResultPolicy(max_tokens=100)
    original = optimizer_module._json_content
    calls = []

    def counting_json_content(value):
        calls.append(value)
        return original(value)

    monkeypatch.setattr(optimizer_module, "_json_content", counting_json_content)

    result, truncated = optimizer_module._fit_structured(record, policy)

    assert truncated is True
    assert isinstance(result, dict)
    assert 0 < len(result) < len(record)
    assert optimizer_module._count_tokens(original(result)) <= policy.max_tokens
    full_dict_calls = [call for call in calls if isinstance(call, dict) and len(call) > 1]
    assert len(full_dict_calls) <= 20
    assert len(calls) <= len(record) + 20


@pytest.mark.asyncio
async def test_blackboard_evicts_expired_and_empty_sessions():
    board = SharedBlackboard()
    await board.write("ttl", "gone", ttl=-1, session_id="expired-session")
    await board.write("keep", "value", session_id="active-session")

    assert "expired-session" not in board._session_data
    assert "expired-session" not in board._session_timestamps
    assert await board.read("keep", session_id="active-session") == "value"

    await board.write("only", "value", session_id="empty-after-read")
    assert await board.read("only", session_id="empty-after-read") == "value"
    assert "empty-after-read" in board._session_data
    await board.write("only", "value", ttl=-1, session_id="empty-after-read")
    await board.read("only", session_id="empty-after-read")
    assert "empty-after-read" not in board._session_data
    assert "empty-after-read" not in board._session_timestamps


@pytest.mark.asyncio
async def test_blackboard_enforces_max_sessions_cap():
    default_board = SharedBlackboard()
    assert default_board.max_sessions == 1024

    board = SharedBlackboard(max_sessions=2)
    await board.write("k", "a", session_id="s1")
    await board.write("k", "b", session_id="s2")
    await board.write("k", "c", session_id="s3")

    assert len(board._session_data) <= 2
    assert len(board._session_timestamps) <= 2
    assert "s1" not in board._session_data
    assert "s2" in board._session_data
    assert "s3" in board._session_data
