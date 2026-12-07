"""可复用 runtime bootstrap：API 与 Worker 使用同一套 ServiceContainer。

Worker 只调用 ``AgentRuntime``，不初始化 FastAPI server。API 侧的实时快路径
仍沿用 ``api/app.py::_run_graph``；本模块是异步 Run 路径（``/api/runs`` +
Celery worker）的执行入口，两者共享同一图与同一 checkpoint 后端。
"""

from __future__ import annotations

import importlib
import os
from typing import Any

from core.logger import get_logger, get_trace_id, set_trace_id

from .context import get_current_run_id, get_current_thread_id
from .errors import PermanentError, TransientError

logger = get_logger("runtime.bootstrap")


class CheckpointEpisodeMismatch(PermanentError):
    """An unfinished checkpoint belongs to a different or unidentified run."""


async def _read_episode_checkpoint(graph: Any, config: dict[str, Any], run_id: str | None) -> Any:
    aget_state = getattr(graph, "aget_state", None)
    if aget_state is None:
        if run_id is not None:
            raise TransientError("Cannot inspect worker checkpoint")
        return None
    try:
        return await aget_state(config)
    except Exception as exc:
        if run_id is not None:
            raise TransientError("Cannot inspect worker checkpoint") from exc
        return None


_IDENTITY_KEYS = ("session_id", "customer_query", "user_id")


def _identity_diag(state: dict[str, Any] | None, values: Any) -> dict[str, Any]:
    """Sanitized, field-level identity comparison for durable-resume mismatches.

    Deliberately records only presence/match/shape, never the values themselves:
    ``customer_query`` is user text and must not leak into logs or error rows.
    """

    if not isinstance(values, dict):
        return {"values_type": type(values).__name__}
    diag: dict[str, Any] = {}
    for key in _IDENTITY_KEYS:
        in_state = bool(state) and key in state
        in_values = key in values
        match = bool(in_state and in_values and state[key] == values[key])
        diag[key] = {
            "in_state": in_state,
            "in_values": in_values,
            "match": match,
            "state_type": type(state.get(key)).__name__ if in_state else None,
            "values_type": type(values.get(key)).__name__ if in_values else None,
        }
    return diag


def _checkpoint_step(snapshot: Any) -> int | None:
    metadata = getattr(snapshot, "metadata", None)
    if isinstance(metadata, dict):
        step = metadata.get("step")
        if isinstance(step, int):
            return step
    return None


def _is_seed_checkpoint(snapshot: Any) -> bool:
    """True for LangGraph's step ``-1`` input checkpoint before any super-step.

    Such a checkpoint is not a resumable episode: no node has committed and the
    input channels are staged in pending writes, so ``values`` may legitimately
    be empty or only partially populated. Rejecting it as foreign/terminal
    turns a normal crash-before-first-checkpoint into a permanent failure, while
    treating it as a completed episode replays nothing. Executing from START
    with the authoritative run state is the correct at-least-once path; the local
    side-effect ledger prevents a duplicate tool execution for the same
    operation key (it does not establish external ERP exactly-once).
    """

    return _checkpoint_step(snapshot) == -1


def _task_diag(snapshot: Any, run_id: str) -> list[dict[str, Any]]:
    """Sanitized task-level diagnostics; never includes task input or results."""
    out: list[dict[str, Any]] = []
    for task in getattr(snapshot, "tasks", ()) or ():
        task_state = getattr(task, "state", None)
        task_values = getattr(task_state, "values", None)
        error = getattr(task, "error", None)
        out.append(
            {
                "name": getattr(task, "name", None),
                "has_state": task_state is not None,
                "episode_run_id_matches": (
                    isinstance(task_values, dict) and task_values.get("episode_run_id") == run_id
                ),
                "result_is_none": getattr(task, "result", None) is None,
                "error": type(error).__name__ if error is not None else None,
            }
        )
    return out


def _validate_checkpoint_owner(
    snapshot: Any, run_id: str | None, *, approval_resume: bool = False
) -> tuple[str, ...]:
    pending = tuple(getattr(snapshot, "next", ()) or ())
    if pending or approval_resume:
        values = getattr(snapshot, "values", None)
        saved_run_id = values.get("episode_run_id") if isinstance(values, dict) else None
        if saved_run_id != run_id or (run_id is not None and not pending):
            logger.warning(
                "checkpoint episode mismatch reason=pending_owner run_id=%s "
                "saved_run_id_matches=%s pending=%s approval_resume=%s step=%s",
                run_id,
                saved_run_id == run_id,
                pending,
                approval_resume,
                _checkpoint_step(snapshot),
            )
            raise CheckpointEpisodeMismatch("Checkpoint does not belong to this active episode")
    return pending


async def episode_pending_owner(
    graph: Any, config: dict[str, Any], run_id: str | None
) -> str | None:
    """Return the run id that owns an *unfinished* checkpoint on this thread.

    Used for same-thread admission: if another run still has an unfinished
    episode on the thread (``next`` non-empty) and it is a different run, the
    caller must wait for that owner instead of failing or stealing the episode.

    Read-only and fail-open: any inspection error returns ``None`` so the caller
    proceeds to the normal (strict) path rather than being blocked by telemetry.
    An empty or terminal checkpoint (``next`` empty) returns ``None``.
    """
    aget_state = getattr(graph, "aget_state", None)
    if aget_state is None:
        return None
    try:
        snapshot = await aget_state(config)
    except Exception:  # noqa: BLE001 - probe must never block execution
        return None
    if snapshot is None:
        return None
    pending = tuple(getattr(snapshot, "next", ()) or ())
    if not pending:
        return None
    values = getattr(snapshot, "values", None)
    if not isinstance(values, dict):
        return None
    owner = values.get("episode_run_id")
    if owner is None or owner == run_id:
        return None
    return owner


async def inspect_episode_checkpoint(
    graph: Any,
    config: dict[str, Any],
    run_id: str | None,
    *,
    approval_resume: bool = False,
    strict: bool = False,
) -> tuple[str, ...]:
    """Validate checkpoint ownership before resuming, never from conversation text."""
    if strict:
        try:
            snapshot = await graph.aget_state(config)
        except Exception as exc:
            raise TransientError("Cannot inspect checkpoint") from exc
        # Even ownerless incomplete legacy turns have no authenticated task ID.
        if run_id is None and (getattr(snapshot, "next", ()) or getattr(snapshot, "tasks", ())):
            raise CheckpointEpisodeMismatch("Incomplete checkpoint requires reconciliation")
    else:
        snapshot = await _read_episode_checkpoint(graph, config, run_id)
    return _validate_checkpoint_owner(snapshot, run_id, approval_resume=approval_resume)


def _completed_episode_result(
    snapshot: Any, run_id: str, state: dict[str, Any] | None
) -> dict[str, Any] | None:
    """Recover a terminal result, not a merely empty next-node list.

    The worker holds the thread lock and still must CAS the database run result.
    Legacy or inconsistent same-run terminal states require reconciliation, not
    a fresh graph execution that might repeat external writes.
    """
    values = getattr(snapshot, "values", None)
    if not isinstance(values, dict) or values.get("episode_run_id") != run_id:
        return None
    if (
        values.get("episode_completed_run_id") != run_id
        or getattr(snapshot, "tasks", ())
        or values.get("__interrupt__")
        or values.get("pending_actions")
        or not isinstance(values.get("response"), str)
        or not state
        or any(
            key not in state or key not in values or state[key] != values[key]
            for key in _IDENTITY_KEYS
        )
    ):
        logger.warning(
            "checkpoint episode mismatch reason=terminal_reconciliation run_id=%s "
            "completed_marker=%s interrupt=%s pending_actions=%s response_is_str=%s "
            "step=%s task_diag=%s identity=%s",
            run_id,
            values.get("episode_completed_run_id") == run_id,
            bool(values.get("__interrupt__")),
            bool(values.get("pending_actions")),
            isinstance(values.get("response"), str),
            _checkpoint_step(snapshot),
            _task_diag(snapshot, run_id),
            _identity_diag(state, values),
        )
        raise CheckpointEpisodeMismatch("Same-run terminal checkpoint requires reconciliation")
    # Return the same graph output shape; the executor retains its approval
    # failure checks, ownership fencing and conditional result commit.
    return dict(values)


async def pending_steps(graph: Any, config: dict[str, Any]) -> tuple[str, ...]:
    """读取该 thread 最新 checkpoint 的待执行节点（无待执行 = 空 tuple）。

    语义：只有「上一次执行**没走完**」（next 非空）才算崩溃恢复。对话历史留存的
    已完成快照（next 为空）不算，那是正常多轮续聊。
    探活失败一律按「无待执行」处理，绝不让 checkpoint 查询异常阻断业务。
    """
    aget_state = getattr(graph, "aget_state", None)
    if aget_state is None:
        return ()
    try:
        snapshot = await aget_state(config)
    except Exception as e:  # pragma: no cover - 探活失败不阻断执行
        logger.debug("checkpoint resume 探测失败: %s", type(e).__name__)
        return ()
    if snapshot is None:
        return ()
    return tuple(getattr(snapshot, "next", ()) or ())


async def invoke_graph_with_resume(
    graph: Any,
    state: dict[str, Any] | None,
    config: dict[str, Any],
    *,
    resume_command: Any = None,
    checkpoint_thread_id: str | None = None,
) -> tuple[dict[str, Any], bool]:
    """执行图：存在未完成 checkpoint 时续跑，否则正常执行。返回 ``(result, resumed)``。

    **必须**区分两种调用方式（LangGraph 1.2.x 实测语义）::

        ainvoke(None, cfg)   -> 从 checkpoint 的 next 继续，不重跑已完成节点
        ainvoke(state, cfg)  -> 从 START 重新执行，并用入参覆盖 channel 值

    因此崩溃恢复若传 state 会退化成「从头重跑」：已完成的上游节点被重复执行，
    其副作用（工具调用、外部写操作）会被重复触发。worker 崩溃恢复的正确语义是
    ``ainvoke(None)``。

    ``resume_command``（human-in-the-loop）
    --------------------------------------
    人工审批恢复**不能**用 ``ainvoke(None)``：实测 langgraph 1.2.2 上对处于
    interrupt 的图调用 ``ainvoke(None, cfg)`` 只会原样再次返回 ``__interrupt__``，
    节点不推进（interrupt 需要一个 resume 值才能解除）。因此审批恢复必须显式传
    ``Command(resume=<decision>)``，此时崩溃恢复分支被跳过。

    同时上报 ``agent_checkpoint_recovery_total``。
    """
    run_id = get_current_run_id()
    if run_id is not None:
        # ``thread_id`` is the logical conversation/run thread (business scope).
        # ``checkpoint_thread_id`` may be an isolated episode namespace when a
        # terminal foreign run left an unfinished checkpoint on the base thread;
        # the ownership guard must compare the *expected checkpoint* namespace,
        # not silently accept an arbitrary one.
        expected_thread_id = checkpoint_thread_id or get_current_thread_id()
        if (
            expected_thread_id is not None
            and config.get("configurable", {}).get("thread_id") != expected_thread_id
        ):
            raise CheckpointEpisodeMismatch("Checkpoint thread does not match worker context")
        snapshot = await _read_episode_checkpoint(graph, config, run_id)
        if resume_command is None and state is not None and _is_seed_checkpoint(snapshot):
            # No super-step has committed. Execute from START with the run's own
            # authoritative state instead of misclassifying the seed as foreign
            # or terminal. The local side-effect ledger prevents a duplicate tool
            # execution for the same operation key; this is the intended
            # at-least-once recovery path and does not claim external ERP
            # exactly-once.
            logger.info(
                "checkpoint is an unexecuted input seed; executing from provided state thread=%s",
                config.get("configurable", {}).get("thread_id"),
            )
            result = await graph.ainvoke(state, config=config)
            return result, False
        pending = tuple(getattr(snapshot, "next", ()) or ())
        if not pending:
            completed = _completed_episode_result(snapshot, run_id, state)
            if completed is not None:
                from . import metrics as run_metrics

                run_metrics.record_checkpoint_recovery(True)
                logger.info("Recovering completed checkpoint without replay")
                return completed, True
        pending = _validate_checkpoint_owner(
            snapshot, run_id, approval_resume=resume_command is not None
        )
        if pending:
            # A matching run ID is necessary, not sufficient. Require the
            # complete trusted runtime identity, including an explicit None
            # for an anonymous principal; missing fields cannot authorize resume.
            values = snapshot.values
            if not state or any(
                key not in state or key not in values or state[key] != values[key]
                for key in _IDENTITY_KEYS
            ):
                logger.warning(
                    "checkpoint episode mismatch reason=pending_identity run_id=%s "
                    "state_present=%s identity=%s",
                    run_id,
                    bool(state),
                    _identity_diag(state, values),
                )
                raise CheckpointEpisodeMismatch(
                    "Pending checkpoint identity requires reconciliation"
                )
    else:
        pending = await pending_steps(graph, config)

    if resume_command is not None:
        # 审批恢复：pending_steps 为空也不代表正常——图可能正挂在 interrupt 上，
        # 交给 LangGraph 用 resume 值解除。
        from . import metrics as run_metrics

        run_metrics.record_checkpoint_recovery(True)
        logger.info(
            "从 interrupt 恢复（人工审批已决策）thread=%s pending=%s",
            config.get("configurable", {}).get("thread_id"),
            pending,
        )
        result = await graph.ainvoke(resume_command, config=config)
        return result, True

    resumed = bool(pending)

    from . import metrics as run_metrics

    run_metrics.record_checkpoint_recovery(resumed)

    if resumed:
        logger.info(
            "从持久化 checkpoint 续跑（跳过已完成节点）thread=%s pending=%s",
            config.get("configurable", {}).get("thread_id"),
            pending,
        )
        result = await graph.ainvoke(None, config=config)
    else:
        result = await graph.ainvoke(state, config=config)
    return result, resumed


class AgentRuntime:
    """持有已初始化的 ServiceContainer，执行 LangGraph。"""

    def __init__(self, container: Any = None):
        self.container = container
        self._started = False

    async def start(self) -> AgentRuntime:
        if self._started:
            return self
        if self.container is None:
            from core.container import ServiceContainer

            self.container = ServiceContainer()
        await self.container.initialize()
        self._started = True
        logger.info("AgentRuntime 初始化完成（worker runtime）")
        return self

    async def stop(self) -> None:
        if self.container is not None:
            try:
                await self.container.close()
            except Exception as e:  # pragma: no cover - 关闭尽力而为
                logger.warning("AgentRuntime 关闭异常: %s", type(e).__name__)
        self._started = False

    async def run(
        self,
        *,
        thread_id: str,
        query: str,
        user_id: str | None = None,
        multimodal_content: list | None = None,
        resume_command: Any = None,
        checkpoint_thread_id: str | None = None,
    ) -> dict[str, Any]:
        """执行图并返回结果。thread_id == session_id（与 API 语义一致）。

        ``resume_command``：审批恢复时传入 ``Command(resume=<decision>)``；为 None
        时走常规执行 / 崩溃恢复（``ainvoke(None)``）。
        """
        if not self._started:
            await self.start()

        from core.industrial import industrial_enabled
        from core.shared_blackboard import set_blackboard_session_id

        if industrial_enabled():
            from core.session.ownership import require_session_owner

            await require_session_owner(thread_id, user_id)
            await self.container.session_mgr.create_session(thread_id)
            self.container.session_mgr.set_user_id(thread_id, user_id)
        set_blackboard_session_id(thread_id)

        from core.state import build_initial_state

        state = build_initial_state(
            session_id=thread_id,
            customer_query=query,
            user_id=user_id,
            multimodal_content=multimodal_content,
            episode_run_id=get_current_run_id(),
            trace_id=get_trace_id(),
        )

        trace_id = state["trace_id"]
        if trace_id:
            set_trace_id(trace_id)

        graph = self.container.graph_app
        config = {"configurable": {"thread_id": checkpoint_thread_id or thread_id}}
        result, _resumed = await invoke_graph_with_resume(
            graph,
            state,
            config,
            resume_command=resume_command,
            checkpoint_thread_id=checkpoint_thread_id,
        )
        return result

    @staticmethod
    async def _pending_steps(graph: Any, config: dict[str, Any]) -> tuple[str, ...]:
        return await pending_steps(graph, config)


_default_runtime: AgentRuntime | None = None


async def get_default_runtime() -> AgentRuntime:
    """返回进程内单例 runtime（惰性初始化）。"""
    global _default_runtime
    if _default_runtime is None or not _default_runtime._started:
        runtime = AgentRuntime()
        await runtime.start()
        _default_runtime = runtime
    return _default_runtime


async def shutdown_default_runtime() -> None:
    """关闭单例 runtime（worker 优雅退出）。"""
    global _default_runtime
    runtime = _default_runtime
    _default_runtime = None
    if runtime is not None:
        await runtime.stop()


def resolve_runtime_provider():
    """解析 worker 使用的 runtime provider。

    默认返回 :func:`get_default_runtime`（真实 ServiceContainer + LangGraph）。
    可通过 ``AGENT_RUN_RUNTIME_PROVIDER=module:callable`` 注入替身，用于无外部
    Provider 凭据的分布式基础设施测试（deterministic fake graph）。这是一个
    依赖注入接缝，不是伪造执行结果——被注入的 provider 仍走完整的 Run 状态机、
    thread lock、retry、DLQ 与 worker 崩溃恢复路径。
    """
    spec = os.getenv("AGENT_RUN_RUNTIME_PROVIDER", "").strip()
    if not spec:
        return get_default_runtime
    module_name, _, attr = spec.partition(":")
    if not module_name or not attr:
        raise ValueError("AGENT_RUN_RUNTIME_PROVIDER 格式应为 'module:callable'")
    module = importlib.import_module(module_name)
    provider = getattr(module, attr, None)
    if not callable(provider):
        raise ValueError(f"AGENT_RUN_RUNTIME_PROVIDER 不可调用: {spec!r}")
    return provider


def reset_default_runtime_for_tests() -> None:
    """仅测试使用：清空单例引用（不关闭）。"""
    global _default_runtime
    _default_runtime = None


__all__ = [
    "AgentRuntime",
    "get_default_runtime",
    "shutdown_default_runtime",
    "resolve_runtime_provider",
    "reset_default_runtime_for_tests",
    "pending_steps",
    "invoke_graph_with_resume",
]
