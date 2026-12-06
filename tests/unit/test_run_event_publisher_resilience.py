"""Observability path must not block the business path.

V4-12 regression: a synchronous Redis client behind ``asyncio.to_thread`` could
hold a lifecycle event for seconds when Redis was unreachable (the historical
same-thread test failed at >3s). Publishing is now bounded by a timeout and a
circuit breaker, and the DB/run ledger remains the authority.
"""

from __future__ import annotations

import asyncio
import time

import pytest

from runtime.events import RunEventPublisher


class _SlowClient:
    def __init__(self, delay: float):
        self.delay = delay
        self.calls = 0

    def xadd(self, *args, **kwargs):  # noqa: ARG002
        self.calls += 1
        time.sleep(self.delay)
        return "1-0"


class _FailingClient:
    def __init__(self):
        self.calls = 0

    def xadd(self, *args, **kwargs):  # noqa: ARG002
        self.calls += 1
        raise ConnectionError("redis down")


@pytest.mark.asyncio
async def test_publish_is_bounded_when_redis_hangs():
    client = _SlowClient(delay=5.0)
    publisher = RunEventPublisher(client, publish_timeout=0.2)
    started = time.perf_counter()
    assert await publisher.publish("run-1", "started", {"thread_id": "t"}) is None
    elapsed = time.perf_counter() - started
    assert elapsed < 1.0, f"observability path blocked for {elapsed:.2f}s"


@pytest.mark.asyncio
async def test_circuit_breaker_fails_fast_after_threshold():
    client = _FailingClient()
    publisher = RunEventPublisher(
        client, publish_timeout=0.2, failure_threshold=2, cooldown_seconds=60
    )
    assert await publisher.publish("run-1", "started", {}) is None
    assert await publisher.publish("run-1", "started", {}) is None
    calls_before = client.calls
    # Third call must not touch the dead endpoint.
    assert await publisher.publish("run-1", "started", {}) is None
    assert client.calls == calls_before


@pytest.mark.asyncio
async def test_success_resets_the_circuit():
    class _Flaky:
        def __init__(self):
            self.n = 0

        def xadd(self, *args, **kwargs):  # noqa: ARG002
            self.n += 1
            if self.n == 1:
                raise ConnectionError("once")
            return "2-0"

    client = _Flaky()
    publisher = RunEventPublisher(client, failure_threshold=1, cooldown_seconds=0)
    assert await publisher.publish("r", "started", {}) is None
    assert await publisher.publish("r", "started", {}) == "2-0"
    assert publisher._consecutive_failures == 0


@pytest.mark.asyncio
async def test_business_caller_still_gets_control_after_event_timeout():
    """The executor must be able to proceed even while the event write is stuck."""
    publisher = RunEventPublisher(_SlowClient(5.0), publish_timeout=0.1)

    async def _business():
        return "ok"

    results = await asyncio.gather(
        publisher.publish("r", "started", {}),
        _business(),
    )
    assert results[1] == "ok"
