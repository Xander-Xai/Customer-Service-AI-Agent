"""Regression tests for L3-01 token quota serialization, atomicity and streaming metering."""

from __future__ import annotations

import asyncio
import json
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from unittest.mock import AsyncMock, MagicMock

import httpx
import pytest
from langchain_core.messages import HumanMessage

from core.token_quota import TokenQuotaManager, UserQuota, _RedisBackend
from core.token_tracker import TokenTracker
from llm.client import LLMServiceError, OpenAICompatibleClient
from runtime.context import reset_run_context, set_run_context


class _FakeRedis:
    """Small Redis hash/eval fake with a lock so EVAL is genuinely atomic."""

    def __init__(self, *, read_delay: float = 0.0):
        self._hashes: dict[str, dict[str, str]] = {}
        self._ttls: dict[str, int] = {}
        self._lock = threading.RLock()
        self._read_delay = read_delay
        self.eval_calls: list[tuple[str, tuple]] = []

    def hset(self, name: str, mapping: dict | None = None) -> int:
        with self._lock:
            data = self._hashes.setdefault(name, {})
            for key, value in (mapping or {}).items():
                data[str(key)] = str(value)
            return len(mapping or {})

    def expire(self, name: str, seconds: int) -> bool:
        with self._lock:
            self._ttls[name] = int(seconds)
            return True

    def hgetall(self, name: str) -> dict[str, str]:
        with self._lock:
            snapshot = dict(self._hashes.get(name, {}))
        if self._read_delay:
            time.sleep(self._read_delay)
        return snapshot

    def scan_iter(self, match: str = "*"):
        with self._lock:
            keys = list(self._hashes)
        if match.endswith("*"):
            prefix = match[:-1]
            keys = [key for key in keys if key.startswith(prefix)]
        return iter(keys)

    def eval(self, script: str, numkeys: int, *args):
        assert numkeys == 1
        assert "HGET" in script
        assert "HSET" in script
        assert "EXPIRE" in script
        assert "last_reset_day" in script
        assert "last_reset_month" in script

        with self._lock:
            self.eval_calls.append((script, args))
            key = args[0]
            argv = args[1:]
            if "HINCRBY" in script:
                return self._eval_consume_locked(key, argv)
            return self._eval_check_locked(key, argv)

    def _eval_consume_locked(self, key: str, argv: tuple):
        tokens, daily_limit, monthly_limit, day, month, ttl, user_id = (
            int(argv[0]),
            int(argv[1]),
            int(argv[2]),
            int(argv[3]),
            int(argv[4]),
            int(argv[5]),
            str(argv[6]),
        )
        data = self._hashes.setdefault(key, {})
        used_today = int(data.get("used_today", "0") or "0")
        used_month = int(data.get("used_this_month", "0") or "0")
        last_day = int(data.get("last_reset_day", "0") or "0")
        last_month = int(data.get("last_reset_month", "0") or "0")
        if last_day != day:
            used_today = 0
            last_day = day
        if last_month != month:
            used_month = 0
            last_month = month
        data["user_id"] = user_id
        data["last_reset_day"] = str(last_day)
        data["last_reset_month"] = str(last_month)
        daily_remaining = max(0, daily_limit - used_today)
        monthly_remaining = max(0, monthly_limit - used_month)
        if daily_remaining < tokens or monthly_remaining < tokens:
            data["used_today"] = str(used_today)
            data["used_this_month"] = str(used_month)
            self._ttls[key] = ttl
            return [0, used_today, used_month]
        used_today += tokens
        used_month += tokens
        data["used_today"] = str(used_today)
        data["used_this_month"] = str(used_month)
        self._ttls[key] = ttl
        return [1, used_today, used_month]

    def _eval_check_locked(self, key: str, argv: tuple):
        day, month, ttl, user_id = (
            int(argv[0]),
            int(argv[1]),
            int(argv[2]),
            str(argv[3]),
        )
        data = self._hashes.setdefault(key, {})
        used_today = int(data.get("used_today", "0") or "0")
        used_month = int(data.get("used_this_month", "0") or "0")
        last_day = int(data.get("last_reset_day", "0") or "0")
        last_month = int(data.get("last_reset_month", "0") or "0")
        if last_day != day:
            used_today = 0
            last_day = day
        if last_month != month:
            used_month = 0
            last_month = month
        data["user_id"] = user_id
        data["used_today"] = str(used_today)
        data["used_this_month"] = str(used_month)
        data["last_reset_day"] = str(last_day)
        data["last_reset_month"] = str(last_month)
        self._ttls[key] = ttl
        return [used_today, used_month, last_day, last_month]


class _RecordingQuotaManager:
    def __init__(self):
        self.checked: list[str] = []
        self.consumed: list[tuple[str, int]] = []
        self._lock = threading.Lock()

    def check_quota(self, user_id: str) -> dict:
        with self._lock:
            self.checked.append(user_id)
        return {"allowed": True, "daily_remaining": 1000, "monthly_remaining": 1000, "reason": ""}

    def consume_tokens(self, user_id: str, tokens: int) -> dict:
        with self._lock:
            self.consumed.append((user_id, tokens))
        return {"success": True, "daily_remaining": 900, "monthly_remaining": 900, "reason": ""}


class _SSEStream:
    def __init__(self, lines: list):
        self._lines = lines

    async def __aenter__(self):
        return self

    async def __aexit__(self, *exc):
        return False

    def raise_for_status(self):
        return None

    async def aiter_lines(self):
        for line in self._lines:
            if isinstance(line, Exception):
                raise line
            yield line


def _sse_content(text: str) -> str:
    return "data: " + json.dumps({"choices": [{"delta": {"content": text}}]})


def _sse_usage(prompt: int, completion: int, total: int, model: str = "test-model") -> str:
    return "data: " + json.dumps(
        {
            "model": model,
            "choices": [],
            "usage": {
                "prompt_tokens": prompt,
                "completion_tokens": completion,
                "total_tokens": total,
            },
        }
    )


def _make_client(max_retries: int = 1) -> OpenAICompatibleClient:
    client = OpenAICompatibleClient(
        api_key="fixture-key",
        base_url="http://provider.invalid/v1",
        model="test-model",
    )
    client.max_retries = max_retries
    client.base_delay = 0
    client.max_delay = 0
    return client


def _redis_backend(fake: _FakeRedis) -> _RedisBackend:
    backend = _RedisBackend.__new__(_RedisBackend)
    backend._client = fake
    backend._prefix = "quota:"
    return backend


@pytest.mark.parametrize("industrial", [False, True])
def test_redis_backend_round_trip_preserves_string_user_id(monkeypatch, industrial):
    monkeypatch.setattr("core.industrial.industrial_enabled", lambda: industrial)
    fake = _FakeRedis()
    backend = _redis_backend(fake)
    quota = UserQuota(
        user_id="customer-1",
        used_today=3,
        used_this_month=7,
        last_reset_day=12,
        last_reset_month=12,
    )

    backend.set("customer-1", quota)

    loaded = backend.get("customer-1")
    assert loaded is not None
    assert loaded.user_id == "customer-1"
    assert isinstance(loaded.user_id, str)
    assert loaded.used_today == 3
    assert loaded.used_this_month == 7
    assert loaded.last_reset_day == 12
    assert loaded.last_reset_month == 12

    all_loaded = backend.get_all()
    assert set(all_loaded) == {"customer-1"}
    assert all_loaded["customer-1"].user_id == "customer-1"
    assert all_loaded["customer-1"].used_today == 3
    assert all_loaded["customer-1"].used_this_month == 7


def test_redis_consume_tokens_is_atomic_under_concurrency(monkeypatch):
    import core.token_quota as token_quota

    monkeypatch.setattr(token_quota, "TOKEN_QUOTA_ENABLED", True)
    monkeypatch.setattr(token_quota, "TOKEN_QUOTA_DAILY", 10)
    monkeypatch.setattr(token_quota, "TOKEN_QUOTA_MONTHLY", 1000)
    fake = _FakeRedis(read_delay=0.02)
    backend = _redis_backend(fake)
    manager = TokenQuotaManager(backend=backend)

    with ThreadPoolExecutor(max_workers=20) as pool:
        results = list(pool.map(lambda _: manager.consume_tokens("customer-1", 1), range(20)))

    assert sum(1 for result in results if result["success"]) == 10
    loaded = backend.get("customer-1")
    assert loaded is not None
    assert loaded.user_id == "customer-1"
    assert loaded.used_today == 10
    assert loaded.used_this_month == 10
    assert fake.eval_calls, "Redis consume_tokens must execute atomically via EVAL"


@pytest.mark.asyncio
async def test_async_invoke_stream_records_usage_and_consumes_quota(monkeypatch):
    import core.token_quota as token_quota
    import core.token_tracker as token_tracker

    tracker = TokenTracker()
    quota = _RecordingQuotaManager()
    monkeypatch.setattr(token_tracker, "_token_tracker", tracker)
    monkeypatch.setattr(token_quota, "get_quota_manager", lambda: quota)

    http = AsyncMock()
    http.stream = MagicMock(
        return_value=_SSEStream(
            [
                _sse_content("hello"),
                _sse_usage(10, 5, 15),
                "data: [DONE]",
            ]
        )
    )
    client = _make_client(max_retries=1)
    monkeypatch.setattr(client, "_get_async_client", AsyncMock(return_value=http))
    tokens = set_run_context("run-1", "thread-1", user_id="customer-1")
    try:
        chunks = [chunk async for chunk in client.async_invoke_stream([HumanMessage(content="hi")])]
    finally:
        reset_run_context(tokens)

    assert chunks == ["hello"]
    assert quota.consumed == [("customer-1", 15)]
    assert tracker.total_calls == 1
    assert tracker.total_prompt_tokens == 10
    assert tracker.total_completion_tokens == 5
    assert tracker.get_summary()["total_tokens"] == 15


@pytest.mark.asyncio
async def test_async_invoke_stream_attributes_agent_from_context(monkeypatch):
    import core.token_quota as token_quota
    import core.token_tracker as token_tracker
    from core.token_tracker import reset_current_agent, set_current_agent

    tracker = TokenTracker()
    quota = _RecordingQuotaManager()
    monkeypatch.setattr(token_tracker, "_token_tracker", tracker)
    monkeypatch.setattr(token_quota, "get_quota_manager", lambda: quota)

    http = AsyncMock()
    http.stream = MagicMock(
        return_value=_SSEStream(
            [
                _sse_content("answer"),
                _sse_usage(8, 4, 12),
                "data: [DONE]",
            ]
        )
    )
    client = _make_client(max_retries=1)
    monkeypatch.setattr(client, "_get_async_client", AsyncMock(return_value=http))
    context_tokens = set_run_context("run-2", "thread-2", user_id="customer-1")
    agent_token = set_current_agent("billing_agent")
    try:
        chunks = [chunk async for chunk in client.async_invoke_stream([HumanMessage(content="hi")])]
    finally:
        reset_current_agent(agent_token)
        reset_run_context(context_tokens)

    assert chunks == ["answer"]
    assert tracker.get_agent_summary()["billing_agent"]["calls"] == 1
    assert tracker.get_agent_summary()["billing_agent"]["total_tokens"] == 12


@pytest.mark.asyncio
async def test_async_invoke_raw_records_usage_and_consumes_quota(monkeypatch):
    import core.token_quota as token_quota
    import core.token_tracker as token_tracker

    tracker = TokenTracker()
    quota = _RecordingQuotaManager()
    monkeypatch.setattr(token_tracker, "_token_tracker", tracker)
    monkeypatch.setattr(token_quota, "get_quota_manager", lambda: quota)

    response = MagicMock()
    response.raise_for_status = MagicMock()
    response.json.return_value = {
        "model": "test-model",
        "choices": [{"message": {"content": "raw ok"}}],
        "usage": {"prompt_tokens": 7, "completion_tokens": 3, "total_tokens": 10},
    }
    http = AsyncMock()
    http.post = AsyncMock(return_value=response)
    client = _make_client()
    monkeypatch.setattr(client, "_get_async_client", AsyncMock(return_value=http))
    tokens = set_run_context("run-3", "thread-3", user_id="customer-1")
    try:
        result = await client.async_invoke_raw(
            [{"role": "user", "content": "hi"}], agent="product_agent"
        )
    finally:
        reset_run_context(tokens)

    assert result.content == "raw ok"
    assert quota.consumed == [("customer-1", 10)]
    assert tracker.total_calls == 1
    assert tracker.total_prompt_tokens == 7
    assert tracker.total_completion_tokens == 3
    assert tracker.get_agent_summary()["product_agent"]["total_tokens"] == 10


@pytest.mark.asyncio
async def test_async_invoke_stream_never_retries_after_yielding(monkeypatch):
    call_count = 0

    def fake_stream(*args, **kwargs):
        nonlocal call_count
        call_count += 1
        if call_count == 1:
            return _SSEStream(
                [
                    _sse_content("hello"),
                    httpx.ReadError("connection dropped mid-stream"),
                ]
            )
        return _SSEStream([_sse_content("REPLAYED"), "data: [DONE]"])

    http = AsyncMock()
    http.stream = MagicMock(side_effect=fake_stream)
    client = _make_client(max_retries=2)
    monkeypatch.setattr(client, "_get_async_client", AsyncMock(return_value=http))

    chunks: list[str] = []
    with pytest.raises(LLMServiceError):
        async for chunk in client.async_invoke_stream([HumanMessage(content="hi")]):
            chunks.append(chunk)

    assert chunks == ["hello"]
    assert call_count == 1


@pytest.mark.asyncio
async def test_async_invoke_stream_retries_before_first_chunk_is_yielded(monkeypatch):
    call_count = 0

    def fake_stream(*args, **kwargs):
        nonlocal call_count
        call_count += 1
        if call_count == 1:
            return _SSEStream([httpx.ReadError("failed before first chunk")])
        return _SSEStream([_sse_content("ok"), "data: [DONE]"])

    http = AsyncMock()
    http.stream = MagicMock(side_effect=fake_stream)
    client = _make_client(max_retries=2)
    monkeypatch.setattr(client, "_get_async_client", AsyncMock(return_value=http))

    chunks = [chunk async for chunk in client.async_invoke_stream([HumanMessage(content="hi")])]

    assert chunks == ["ok"]
    assert call_count == 2


@pytest.mark.asyncio
async def test_admit_attempt_offloads_quota_check_to_thread(monkeypatch):
    import core.token_quota as token_quota

    main_thread = threading.get_ident()
    check_finished = threading.Event()
    seen: dict = {}

    class SlowQuotaManager:
        def check_quota(self, user_id: str) -> dict:
            seen["thread"] = threading.get_ident()
            seen["user_id"] = user_id
            time.sleep(0.2)
            check_finished.set()
            return {"allowed": True, "daily_remaining": 100, "monthly_remaining": 100}

    monkeypatch.setattr(token_quota, "get_quota_manager", lambda: SlowQuotaManager())
    monkeypatch.setattr("core.industrial.industrial_enabled", lambda: False)
    client = _make_client()

    async def ticker():
        await asyncio.sleep(0.02)
        seen["ticker_saw_finished"] = check_finished.is_set()

    await asyncio.gather(
        client._admit_attempt(
            {"messages": [{"role": "user", "content": "hi"}], "max_tokens": 10},
            "customer-1",
        ),
        ticker(),
    )

    assert seen["thread"] != main_thread
    assert seen["user_id"] == "customer-1"
    assert seen["ticker_saw_finished"] is False
