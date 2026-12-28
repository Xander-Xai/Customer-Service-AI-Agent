"""L3-03 regressions: HITL identity/expiry, runtime fencing, async auth, health, alerts."""

from __future__ import annotations

import asyncio
import threading
import time
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest


def test_reviewer_id_prefers_immutable_id_and_user_id_before_username():
    from api.routes.approvals import _reviewer_id

    request = SimpleNamespace(headers={})
    reviewer_with_id = SimpleNamespace(
        id=42,
        user_id="uid-42",
        username="boss",
        email="boss@example.com",
    )
    assert _reviewer_id(request, reviewer_with_id) == "42"

    reviewer_with_user_id = SimpleNamespace(
        user_id="uid-7",
        username="boss",
        email="boss@example.com",
    )
    assert _reviewer_id(request, reviewer_with_user_id) == "uid-7"


def test_expired_consumption_payload_uses_expired_decision_not_stale_row_decision():
    from core.hitl.approval_service import ApprovalService

    now = datetime.now(timezone.utc)
    pending_row = SimpleNamespace(
        approval_id="approval-expired",
        expires_at=now - timedelta(seconds=5),
        decision={"decision": "approve", "reason": "STALE"},
        reviewer_id="stale-reviewer",
        action="staging_refund",
        risk_level="high",
    )

    class _Result:
        def __init__(self, row=None, rowcount=0):
            self._row = row
            self.rowcount = rowcount

        def scalar_one_or_none(self):
            return self._row

    class _Session:
        def __init__(self):
            self._executions = 0

        def execute(self, _statement):
            self._executions += 1
            if self._executions == 1:
                return _Result(None)
            if self._executions == 2:
                return _Result(pending_row)
            return _Result(None, rowcount=1)

        def commit(self):
            pass

        def close(self):
            pass

    service = ApprovalService(session_factory=lambda: _Session())
    payload = service.consume_resume("run-expired", now=now)

    assert payload is not None
    assert payload["decision"] == "expired"
    assert "TTL" in payload["reason"]
    assert payload["reason"] != "STALE"


def test_mark_resumed_running_returns_none_when_already_running_under_another_owner():
    from runtime.repository import AgentRunRepository
    from runtime.run_service import RunService
    from runtime.statuses import RunStatus
    from tests.unit.runtime_helpers import dispose, make_sqlite_session_factory

    session_factory, engine, path = make_sqlite_session_factory()
    try:
        service = RunService(repository=AgentRunRepository(session_factory=session_factory))
        run = service.create_run(
            query="q",
            session_id="T-l3-03-duplicate-resume",
            status=RunStatus.WAITING_APPROVAL.value,
        )
        first = service.mark_resumed_running(
            run["id"], worker_id="owner-a", task_id="task-a", lease_seconds=60
        )
        assert first is not None
        assert first["worker_id"] == "owner-a"

        duplicate = service.mark_resumed_running(
            run["id"], worker_id="owner-b", task_id="task-b", lease_seconds=60
        )
        assert duplicate is None

        stored = service.get_run(run["id"])
        assert stored["status"] == RunStatus.RUNNING.value
        assert stored["worker_id"] == "owner-a"
    finally:
        dispose(engine, path)


@pytest.mark.asyncio
async def test_heartbeat_loop_signals_ownership_loss_on_sustained_lock_false():
    from runtime.executor import _FenceGuard, _heartbeat_loop

    class _Svc:
        def heartbeat(self, run_id, *, worker_id, lease_seconds):
            return True

    class _Lock:
        async def refresh(self, thread_id, owner, ttl_seconds):
            return False

    guard = _FenceGuard()
    task = asyncio.create_task(
        _heartbeat_loop(
            _Svc(),
            "run-lock-false",
            "worker-1",
            60.0,
            0.01,
            lock=_Lock(),
            thread_id="thread-lock-false",
            lock_ttl_seconds=30.0,
            guard=guard,
        )
    )
    try:
        for _ in range(35):
            if guard.ownership_lost:
                break
            await asyncio.sleep(0.1)
        assert guard.ownership_lost is True
    finally:
        task.cancel()
        await asyncio.gather(task, return_exceptions=True)


@pytest.mark.asyncio
async def test_heartbeat_loop_signals_ownership_loss_on_sustained_lock_exception():
    from runtime.errors import ThreadLockBackendError
    from runtime.executor import _FenceGuard, _heartbeat_loop

    class _Svc:
        def heartbeat(self, run_id, *, worker_id, lease_seconds):
            return True

    class _Lock:
        async def refresh(self, thread_id, owner, ttl_seconds):
            raise ThreadLockBackendError("lock backend unavailable")

    guard = _FenceGuard()
    task = asyncio.create_task(
        _heartbeat_loop(
            _Svc(),
            "run-lock-error",
            "worker-1",
            60.0,
            0.01,
            lock=_Lock(),
            thread_id="thread-lock-error",
            lock_ttl_seconds=30.0,
            guard=guard,
        )
    )
    try:
        for _ in range(35):
            if guard.ownership_lost:
                break
            await asyncio.sleep(0.1)
        assert guard.ownership_lost is True
    finally:
        task.cancel()
        await asyncio.gather(task, return_exceptions=True)


@pytest.mark.asyncio
async def test_transient_single_lock_false_does_not_signal_ownership_loss():
    from runtime.executor import _FenceGuard, _heartbeat_loop

    class _Svc:
        def heartbeat(self, run_id, *, worker_id, lease_seconds):
            return True

    class _Lock:
        def __init__(self):
            self.calls = 0

        async def refresh(self, thread_id, owner, ttl_seconds):
            self.calls += 1
            return self.calls > 1

    guard = _FenceGuard()
    task = asyncio.create_task(
        _heartbeat_loop(
            _Svc(),
            "run-lock-transient",
            "worker-1",
            60.0,
            0.01,
            lock=_Lock(),
            thread_id="thread-lock-transient",
            lock_ttl_seconds=30.0,
            guard=guard,
        )
    )
    try:
        await asyncio.sleep(2.3)
        assert guard.ownership_lost is False
    finally:
        task.cancel()
        await asyncio.gather(task, return_exceptions=True)


@pytest.mark.asyncio
async def test_sustained_thread_lock_loss_cancels_supervised_run_task():
    from runtime.executor import ExecutionFenced, _FenceGuard, _heartbeat_loop, _supervise_execution

    class _Svc:
        def heartbeat(self, run_id, *, worker_id, lease_seconds):
            return True

    class _Lock:
        async def refresh(self, thread_id, owner, ttl_seconds):
            return False

    cancelled = asyncio.Event()
    started = asyncio.Event()

    async def _run():
        started.set()
        try:
            await asyncio.sleep(60)
        except asyncio.CancelledError:
            cancelled.set()
            raise
        return {"response": "unexpected"}

    guard = _FenceGuard()
    run_task = asyncio.create_task(_run())
    await started.wait()
    heartbeat = asyncio.create_task(
        _heartbeat_loop(
            _Svc(),
            "run-fenced",
            "worker-1",
            60.0,
            0.01,
            lock=_Lock(),
            thread_id="thread-fenced",
            lock_ttl_seconds=30.0,
            guard=guard,
        )
    )
    try:
        with pytest.raises(ExecutionFenced):
            await asyncio.wait_for(_supervise_execution(run_task, guard), timeout=4.0)
        assert cancelled.is_set()
    finally:
        heartbeat.cancel()
        await asyncio.gather(heartbeat, return_exceptions=True)
        if not run_task.done():
            run_task.cancel()
            await asyncio.gather(run_task, return_exceptions=True)


def test_auth_register_offloads_sync_service_call(monkeypatch):
    import auth.router as auth_router

    main_thread = threading.get_ident()
    seen: dict[str, int] = {}

    def _fake_register(username, password, display_name):
        seen["thread"] = threading.get_ident()
        return {"success": True, "user_id": 7, "username": username}

    class _DB:
        def add(self, _entry):
            pass

        def commit(self):
            pass

    monkeypatch.setattr(auth_router, "register_user", _fake_register)
    data = SimpleNamespace(username="alice", password="password123", display_name="Alice")
    request = SimpleNamespace(client=None)
    result = asyncio.run(auth_router.api_register(data, request, db=_DB()))

    assert result["user_id"] == 7
    assert seen["thread"] != main_thread


def test_auth_refresh_offloads_sync_service_call(monkeypatch):
    import auth.router as auth_router

    main_thread = threading.get_ident()
    seen: dict[str, int] = {}

    def _fake_refresh(refresh_token):
        seen["thread"] = threading.get_ident()
        return {"access_token": "new-token"}

    monkeypatch.setattr(auth_router, "refresh_access_token", _fake_refresh)
    result = asyncio.run(auth_router.api_refresh(SimpleNamespace(refresh_token="refresh-token")))

    assert result["access_token"] == "new-token"
    assert seen["thread"] != main_thread


def test_auth_me_offloads_get_current_user(monkeypatch):
    import auth.router as auth_router

    main_thread = threading.get_ident()
    seen: dict[str, int] = {}

    def _fake_current_user(token):
        seen["thread"] = threading.get_ident()
        return SimpleNamespace(
            id=1,
            username="alice",
            role="customer",
            display_name="Alice",
            created_at=None,
            last_login_at=None,
        )

    monkeypatch.setattr(auth_router, "get_current_user", _fake_current_user)
    request = SimpleNamespace(headers={"Authorization": "Bearer token"})
    result = asyncio.run(auth_router.api_me(request))

    assert result["username"] == "alice"
    assert seen["thread"] != main_thread


def _fake_health_state(get_redis_client=lambda: None):
    return SimpleNamespace(
        _cached_health_status=None,
        _cached_health_time=0,
        circuit_breaker=None,
        module_load_time=time.time() - 10,
        get_redis_client=get_redis_client,
        container=SimpleNamespace(
            knowledge_base=SimpleNamespace(available=False),
            llm=None,
        ),
    )


def test_health_pings_redis_via_to_thread(monkeypatch):
    import api.routes.monitoring as monitoring

    main_thread = threading.get_ident()
    seen: dict[str, int] = {}

    class _Redis:
        def ping(self):
            seen["thread"] = threading.get_ident()
            return True

    state = _fake_health_state(get_redis_client=lambda: _Redis())
    monkeypatch.setattr(
        "core.config.evaluate_llm_api_key",
        lambda: SimpleNamespace(usable=True, configured=True, reason="ok", length=10),
    )
    request = SimpleNamespace(app=SimpleNamespace(state=state))

    result = asyncio.run(monitoring.health(request))

    assert result["components"]["redis"]["connected"] is True
    assert seen["thread"] != main_thread


def test_health_returns_503_when_unhealthy(monkeypatch):
    from fastapi import FastAPI
    from fastapi.testclient import TestClient

    from api.routes.monitoring import router

    monkeypatch.setattr(
        "core.config.evaluate_llm_api_key",
        lambda: SimpleNamespace(usable=False, configured=False, reason="empty", length=0),
    )
    app = FastAPI()
    app.include_router(router)
    app.state._cached_health_status = None
    app.state._cached_health_time = 0
    app.state.circuit_breaker = None
    app.state.module_load_time = time.time() - 10
    app.state.get_redis_client = lambda: None
    app.state.container = SimpleNamespace(
        knowledge_base=SimpleNamespace(available=False),
        llm=None,
    )

    with TestClient(app) as client:
        response = client.get("/api/health")

    assert response.status_code == 503
    assert response.json()["status"] == "unhealthy"


def test_health_returns_200_when_not_unhealthy():
    from fastapi import FastAPI
    from fastapi.testclient import TestClient

    from api.routes.monitoring import router

    app = FastAPI()
    app.include_router(router)
    app.state._cached_health_status = {
        "status": "degraded",
        "version": "test",
        "components": {},
    }
    app.state._cached_health_time = time.time()

    with TestClient(app) as client:
        response = client.get("/api/health")

    assert response.status_code == 200
    assert response.json()["status"] == "degraded"


@pytest.mark.asyncio
async def test_check_and_upgrade_alerts_emergency_timeout_attribute_exists(monkeypatch):
    from alerts.notifier import AlertNotifier

    notifier = AlertNotifier()
    sent = AsyncMock()
    monkeypatch.setattr(notifier, "send_alert", sent)
    notifier.active_alerts = {
        "disk:emergency": {
            "severity": "emergency",
            "timestamp": time.time() - notifier.UPGRADE_TIMEOUT_EMERGENCY - 10,
            "escalated": False,
        }
    }

    await notifier.check_and_upgrade_alerts()

    sent.assert_awaited_once()
