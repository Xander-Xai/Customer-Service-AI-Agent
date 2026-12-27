import pytest

from core.tool_result_cache import InMemoryToolResultCache

SCOPE = {"user_id": "u1", "session_id": "s1"}


@pytest.mark.asyncio
async def test_hard_cap_evicts_entries_under_flood():
    now = [100.0]
    cache = InMemoryToolResultCache(clock=lambda: now[0], max_entries=10)
    for i in range(50):
        await cache.set("t", {"i": i}, {"v": i}, scope=SCOPE, ttl_seconds=60)

    assert len(cache._entries) <= 10
    assert len(cache._entries) == 10
    assert await cache.get("t", {"i": 0}, scope=SCOPE) is None
    assert await cache.get("t", {"i": 49}, scope=SCOPE) == {"v": 49}


@pytest.mark.asyncio
async def test_get_promotes_key_and_untouched_older_key_is_evicted():
    now = [100.0]
    cache = InMemoryToolResultCache(clock=lambda: now[0], max_entries=3)
    for i in range(3):
        await cache.set("t", {"i": i}, {"v": i}, scope=SCOPE, ttl_seconds=60)

    assert await cache.get("t", {"i": 0}, scope=SCOPE) == {"v": 0}

    await cache.set("t", {"i": 3}, {"v": 3}, scope=SCOPE, ttl_seconds=60)

    assert await cache.get("t", {"i": 1}, scope=SCOPE) is None
    assert await cache.get("t", {"i": 0}, scope=SCOPE) == {"v": 0}
    assert await cache.get("t", {"i": 2}, scope=SCOPE) == {"v": 2}
    assert await cache.get("t", {"i": 3}, scope=SCOPE) == {"v": 3}


@pytest.mark.asyncio
async def test_expired_entries_are_purged_before_live_hot_entries_on_capacity():
    now = [100.0]
    cache = InMemoryToolResultCache(clock=lambda: now[0], max_entries=2)
    await cache.set("t", {"i": 0}, {"v": 0}, scope=SCOPE, ttl_seconds=10)
    await cache.set("t", {"i": 1}, {"v": 1}, scope=SCOPE, ttl_seconds=100)

    now[0] = 120.0
    await cache.set("t", {"i": 2}, {"v": 2}, scope=SCOPE, ttl_seconds=100)

    assert len(cache._entries) == 2
    assert await cache.get("t", {"i": 0}, scope=SCOPE) is None
    assert await cache.get("t", {"i": 1}, scope=SCOPE) == {"v": 1}
    assert await cache.get("t", {"i": 2}, scope=SCOPE) == {"v": 2}


@pytest.mark.asyncio
async def test_zero_max_entries_disables_storage_safely():
    now = [100.0]
    cache = InMemoryToolResultCache(clock=lambda: now[0], max_entries=0)

    await cache.set("t", {"i": 0}, {"v": 0}, scope=SCOPE, ttl_seconds=60)

    assert len(cache._entries) == 0
    assert await cache.get("t", {"i": 0}, scope=SCOPE) is None


def test_negative_max_entries_raises_value_error():
    with pytest.raises(ValueError):
        InMemoryToolResultCache(max_entries=-1)


@pytest.mark.asyncio
async def test_updating_existing_key_refreshes_recency_without_double_counting_capacity():
    now = [100.0]
    cache = InMemoryToolResultCache(clock=lambda: now[0], max_entries=2)
    await cache.set("t", {"i": 0}, {"v": 0}, scope=SCOPE, ttl_seconds=60)
    await cache.set("t", {"i": 1}, {"v": 1}, scope=SCOPE, ttl_seconds=60)

    await cache.set("t", {"i": 0}, {"v": "updated"}, scope=SCOPE, ttl_seconds=60)

    assert len(cache._entries) == 2

    await cache.set("t", {"i": 2}, {"v": 2}, scope=SCOPE, ttl_seconds=60)

    assert len(cache._entries) == 2
    assert await cache.get("t", {"i": 1}, scope=SCOPE) is None
    assert await cache.get("t", {"i": 0}, scope=SCOPE) == {"v": "updated"}
    assert await cache.get("t", {"i": 2}, scope=SCOPE) == {"v": 2}


@pytest.mark.asyncio
async def test_invalidate_removes_target_key_cleanly():
    now = [100.0]
    cache = InMemoryToolResultCache(clock=lambda: now[0], max_entries=10)
    await cache.set("t", {"i": 0}, {"v": 0}, scope=SCOPE, ttl_seconds=60)
    await cache.set("t", {"i": 1}, {"v": 1}, scope=SCOPE, ttl_seconds=60)

    await cache.invalidate("t", {"i": 0}, scope=SCOPE)

    assert len(cache._entries) == 1
    assert await cache.get("t", {"i": 0}, scope=SCOPE) is None
    assert await cache.get("t", {"i": 1}, scope=SCOPE) == {"v": 1}


def test_default_constructor_uses_1024_max_entries():
    cache = InMemoryToolResultCache()

    assert cache._max_entries == 1024
