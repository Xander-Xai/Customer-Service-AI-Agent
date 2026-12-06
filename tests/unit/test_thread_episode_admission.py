"""同 thread 未完成 episode 的 admission 契约（CheckpointEpisodeMismatch 修复）。

回归背景：900 任务 durable soak 在共享 thread 上出现 3 次
``CheckpointEpisodeMismatch``。根因之一是：上一个 Run 崩溃后遗留的未完成
checkpoint（owner 仍是另一个仍可恢复的 Run）会让**无辜的**后来 Run 在
``invoke_graph_with_resume`` 里被直接判为 permanent error，而不是等待 owner。

修复契约（见 ``runtime/executor.py`` 预检 + ``runtime.bootstrap.episode_pending_owner``）：
  - 若线程上仍有未完成 checkpoint 且其 owner 是一个**活跃** Run
    （QUEUED/RUNNING/RETRYING），后来 Run 在 claim 之前 defer：
    状态保持可执行、attempt 不增长、绝不执行图、绝不抢占他人 episode；
  - 一旦 checkpoint 完成（``next`` 为空），后来 Run 正常从头执行；
  - ``episode_pending_owner`` 对空/已完成/自身 checkpoint 一律返回 None；
  - 严格归属检查（invoke_graph_with_resume）保持不变，不作为等待路径。
"""

from __future__ import annotations

import pytest

from runtime.bootstrap import episode_pending_owner
from runtime.executor import execute_run
from runtime.repository import AgentRunRepository
from runtime.run_service import RunService
from runtime.statuses import RunStatus
from runtime.thread_lock import InMemoryThreadLock
from tests.unit.runtime_helpers import (
    RecordingDispatcher,
    dispose,
    make_sqlite_session_factory,
)


class _NoopPublisher:
    async def publish(self, run_id: str, event: str, payload: dict) -> None:  # noqa: ARG002
        return None


class _Snapshot:
    def __init__(self, next_steps, values):
        self.next = tuple(next_steps)
        self.values = values
        self.tasks = ()
        self.metadata = {"step": 3}


class _Graph:
    def __init__(self, snapshot):
        self._snapshot = snapshot

    async def aget_state(self, config):  # noqa: ARG002
        return self._snapshot


class _Container:
    def __init__(self, graph):
        self.graph_app = graph


class _Runtime:
    def __init__(self, graph):
        self.container = _Container(graph)
        self.run_calls = 0

    async def run(self, **kwargs):  # noqa: ARG002
        self.run_calls += 1
        return {"response": "ok"}


def _make_service():
    session_factory, engine, path = make_sqlite_session_factory()
    service = RunService(repository=AgentRunRepository(session_factory=session_factory))
    service.event_publisher = _NoopPublisher()
    return service, engine, path


def _provider(runtime):
    async def _provide():
        return runtime

    return _provide


@pytest.mark.unit
async def test_episode_pending_owner_empty_next_is_none():
    graph = _Graph(_Snapshot((), {"episode_run_id": "run-a"}))
    assert await episode_pending_owner(graph, {"configurable": {"thread_id": "t"}}, "run-b") is None


@pytest.mark.unit
async def test_episode_pending_owner_same_run_is_none():
    graph = _Graph(_Snapshot(("work",), {"episode_run_id": "run-a"}))
    assert await episode_pending_owner(graph, {"configurable": {"thread_id": "t"}}, "run-a") is None


@pytest.mark.unit
async def test_episode_pending_owner_foreign_run_is_returned():
    graph = _Graph(_Snapshot(("work",), {"episode_run_id": "run-a"}))
    assert (
        await episode_pending_owner(graph, {"configurable": {"thread_id": "t"}}, "run-b") == "run-a"
    )


@pytest.mark.unit
async def test_episode_pending_owner_read_error_fails_open():
    class _Boom:
        async def aget_state(self, config):  # noqa: ARG002
            raise RuntimeError("checkpoint db down")

    assert (
        await episode_pending_owner(_Boom(), {"configurable": {"thread_id": "t"}}, "run-b") is None
    )


@pytest.mark.unit
async def test_foreign_active_episode_defers_without_claiming_or_running():
    service, engine, path = _make_service()
    try:
        owner = service.create_run(query="owner", session_id="T-shared")
        service.mark_running(owner["id"], worker_id="owner", lease_seconds=120)
        newcomer = service.create_run(query="newcomer", session_id="T-shared")

        runtime = _Runtime(_Graph(_Snapshot(("work",), {"episode_run_id": owner["id"]})))
        dispatcher = RecordingDispatcher()
        status = await execute_run(
            newcomer["id"],
            service=service,
            runtime_provider=_provider(runtime),
            dispatcher=dispatcher,
            lock_manager=InMemoryThreadLock(),
            worker_id="w-new",
        )

        # 等待 owner：保持可执行、未执行图、attempt 未增长。
        assert status in (RunStatus.QUEUED.value, RunStatus.RETRYING.value)
        assert runtime.run_calls == 0
        row = service.get_run(newcomer["id"])
        assert row["status"] in (RunStatus.QUEUED.value, RunStatus.RETRYING.value)
        assert int(row["attempt"]) == 0
        assert dispatcher.calls, "defer 必须重新投递，否则会永远停滞"
    finally:
        dispose(engine, path)


@pytest.mark.unit
async def test_completed_episode_lets_newcomer_start_fresh():
    service, engine, path = _make_service()
    try:
        owner = service.create_run(query="owner", session_id="T-shared")
        service.mark_running(owner["id"], worker_id="owner", lease_seconds=120)
        newcomer = service.create_run(query="newcomer", session_id="T-shared")

        # owner 的 episode 已完成：next 为空 -> 不是 foreign pending。
        runtime = _Runtime(_Graph(_Snapshot((), {"episode_run_id": owner["id"]})))
        status = await execute_run(
            newcomer["id"],
            service=service,
            runtime_provider=_provider(runtime),
            dispatcher=RecordingDispatcher(),
            lock_manager=InMemoryThreadLock(),
            worker_id="w-new",
        )
        assert status == RunStatus.SUCCEEDED.value
        assert runtime.run_calls == 1
    finally:
        dispose(engine, path)


class _FailingDispatcher:
    async def __call__(self, run_id: str, countdown: float | None = None):  # noqa: ARG002
        raise ConnectionError("broker down")


@pytest.mark.unit
async def test_foreign_active_episode_dispatch_failure_escapes_and_never_executes():
    """B1 regression: a deferred run must NOT execute if the retry publish fails.

    ``RetryPublicationError`` is a deliberate escape hatch (see executor). If the
    pre-check swallowed it and continued, the run would execute while another run
    still owns the thread's unfinished episode.
    """
    from runtime.executor import RetryPublicationError

    service, engine, path = _make_service()
    try:
        owner = service.create_run(query="owner", session_id="T-b1")
        service.mark_running(owner["id"], worker_id="owner", lease_seconds=120)
        newcomer = service.create_run(query="newcomer", session_id="T-b1")

        runtime = _Runtime(_Graph(_Snapshot(("work",), {"episode_run_id": owner["id"]})))
        with pytest.raises(RetryPublicationError):
            await execute_run(
                newcomer["id"],
                service=service,
                runtime_provider=_provider(runtime),
                dispatcher=_FailingDispatcher(),
                lock_manager=InMemoryThreadLock(),
                worker_id="w-new",
            )
        assert runtime.run_calls == 0, "graph must not execute when the owner is active"
        assert int(service.get_run(newcomer["id"])["attempt"]) == 0
    finally:
        dispose(engine, path)


class _RuntimeRecording(_Runtime):
    def __init__(self, graph):
        super().__init__(graph)
        self.kwargs: list[dict] = []

    async def run(self, **kwargs):  # noqa: ARG002
        self.run_calls += 1
        self.kwargs.append(dict(kwargs))
        return {"response": "ok"}


@pytest.mark.unit
@pytest.mark.parametrize("terminal", ["CANCELLED", "FAILED", "DEAD_LETTER", "SUCCEEDED"])
async def test_terminal_owner_with_unfinished_checkpoint_is_isolated_not_poisoned(terminal):
    """V4-06: a terminal run's leftover checkpoint must not poison later turns.

    The fix must not delete or steal the foreign checkpoint; the newcomer runs in
    an episode-scoped checkpoint namespace so old evidence stays intact and the
    thread becomes usable again.
    """
    service, engine, path = _make_service()
    try:
        owner = service.create_run(query="owner", session_id="T-terminal")
        service.mark_running(owner["id"], worker_id="owner", lease_seconds=120)
        if terminal == "CANCELLED":
            service.cancel_run(owner["id"])
        elif terminal == "FAILED":
            service.mark_failed(
                owner["id"], error_type="permanent", error_code="X", error_message="x"
            )
        elif terminal == "DEAD_LETTER":
            service.mark_dead_letter(owner["id"], error_code="X", error_message="x")
        else:
            service.mark_succeeded(owner["id"], result={"response": "done"})

        newcomer = service.create_run(query="newcomer", session_id="T-terminal")
        runtime = _RuntimeRecording(_Graph(_Snapshot(("work",), {"episode_run_id": owner["id"]})))
        status = await execute_run(
            newcomer["id"],
            service=service,
            runtime_provider=_provider(runtime),
            dispatcher=RecordingDispatcher(),
            lock_manager=InMemoryThreadLock(),
            worker_id="w-new",
        )
        assert status == RunStatus.SUCCEEDED.value
        assert runtime.run_calls == 1
        scope = runtime.kwargs[0].get("checkpoint_thread_id")
        assert scope == f"T-terminal#episode::{newcomer['id']}"
        assert scope != "T-terminal"
    finally:
        dispose(engine, path)


@pytest.mark.unit
async def test_waiting_approval_owner_is_never_isolated():
    """A legally waiting approval is not terminal and must not be cleaned up."""
    service, engine, path = _make_service()
    try:
        owner = service.create_run(query="owner", session_id="T-approval")
        service.mark_running(owner["id"], worker_id="owner", lease_seconds=120)
        service.mark_waiting_approval(owner["id"], expected_worker_id="owner")
        newcomer = service.create_run(query="newcomer", session_id="T-approval")
        runtime = _RuntimeRecording(_Graph(_Snapshot(("work",), {"episode_run_id": owner["id"]})))
        status = await execute_run(
            newcomer["id"],
            service=service,
            runtime_provider=_provider(runtime),
            dispatcher=RecordingDispatcher(),
            lock_manager=InMemoryThreadLock(),
            worker_id="w-new",
        )
        assert status in (RunStatus.QUEUED.value, RunStatus.RETRYING.value)
        assert runtime.run_calls == 0
    finally:
        dispose(engine, path)


class _FixedSignatureRuntime:
    def __init__(self, graph):
        self.container = _Container(graph)
        self.run_calls = 0

    async def run(self, *, thread_id, query, user_id=None, multimodal_content=None):  # noqa: ARG002
        self.run_calls += 1
        return {"response": "ok"}


@pytest.mark.unit
async def test_terminal_isolation_fails_closed_when_runtime_lacks_the_kwarg():
    service, engine, path = _make_service()
    try:
        owner = service.create_run(query="owner", session_id="T-nowrap")
        service.mark_running(owner["id"], worker_id="owner", lease_seconds=120)
        service.cancel_run(owner["id"])
        newcomer = service.create_run(query="newcomer", session_id="T-nowrap")
        runtime = _FixedSignatureRuntime(
            _Graph(_Snapshot(("work",), {"episode_run_id": owner["id"]}))
        )
        status = await execute_run(
            newcomer["id"],
            service=service,
            runtime_provider=_provider(runtime),
            dispatcher=RecordingDispatcher(),
            lock_manager=InMemoryThreadLock(),
            worker_id="w-new",
        )
        # Fails closed: never silently writes into the poisoned base thread.
        assert status == RunStatus.FAILED.value
        assert runtime.run_calls == 0
    finally:
        dispose(engine, path)
