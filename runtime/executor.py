"""AgentRun 执行器（worker 逻辑，与 Celery 解耦以便单测）。

可靠性流程::

    thread lock -> RUNNING(worker lease) -> graph -> SUCCEEDED
    竞争          -> 保持 QUEUED/RETRYING + next_retry_at 延迟重调度（不 busy-loop）
    transient     -> RETRYING(attempt+1, 指数退避) -> 重新投递
    retry 用尽    -> DEAD_LETTER（写 application-level DLQ）
    permanent     -> FAILED（不 retry）
    终态重复投递  -> no-op（application-level run 幂等）

注意：这是 at-least-once delivery + application-level idempotency，不是端到端
exactly-once。外部副作用由 tool side-effect ledger 去重（见 side_effects.py）。
"""

from __future__ import annotations

import asyncio
import contextlib
import os
import socket
import time
import uuid
from collections.abc import Awaitable, Callable
from typing import Any

from core.logger import get_logger, set_trace_id

from . import metrics
from .context import reset_run_context, set_run_context
from .errors import (
    ThreadLockBackendError,
    classify_exception,
    is_retryable,
    safe_error_message,
)
from .events import (
    EVENT_COMPLETED,
    EVENT_FAILED,
    EVENT_RETRY,
    EVENT_STARTED,
    RunEventPublisher,
)
from .retry import compute_backoff
from .run_service import RunNotFound, RunOwnershipLost, RunService
from .statuses import TERMINAL_STATUSES, InvalidRunTransition, RunStatus

logger = get_logger("runtime.executor")

RuntimeProvider = Callable[[], Awaitable[Any]]
Dispatcher = Callable[..., Awaitable[Any]]


def _new_worker_id() -> str:
    return f"{socket.gethostname()}:{os.getpid()}:{uuid.uuid4().hex[:8]}"


def _resolve_probe_graph(runtime: Any, thread_id: str) -> Any:
    """Resolve a graph usable for a read-only ``aget_state`` checkpoint probe.

    The production runtime exposes ``container.graph_app``. Some injected
    evidence runtimes (the durable soak) build a per-thread graph lazily, so we
    also accept an explicit ``graph_for_thread`` factory. Returning ``None`` is
    safe: the caller then falls back to the strict ownership guard inside
    ``invoke_graph_with_resume`` (fail-closed, never steals an episode).
    """
    container = getattr(runtime, "container", None)
    graph = getattr(container, "graph_app", None) if container is not None else None
    if graph is not None:
        return graph
    factory = getattr(runtime, "graph_for_thread", None)
    if callable(factory):
        try:
            return factory(thread_id)
        except Exception:  # noqa: BLE001 - probe is best-effort
            return None
    return None


def _approved_write_failed(result: Any) -> bool:
    """Failed approved side effects must not be persisted as SUCCEEDED runs."""
    if not isinstance(result, dict):
        return False
    items = result.get("approval_results") or []
    return isinstance(items, list) and any(
        isinstance(item, dict) and str(item.get("status", "")).lower() == "error" for item in items
    )


def _awaiting_approval(result: Any) -> bool:
    """执行结果是否表示图正挂在人工审批的 interrupt 上。

    LangGraph 在 interrupt 时不抛异常，而是在返回值注入 ``__interrupt__``。实测
    （langgraph 1.2.2）：该 key 非空 == 节点待重放 == 需要人工决策。
    """
    if not isinstance(result, dict):
        return False
    return bool(result.get("__interrupt__"))


def _build_resume_command(run_id: str) -> Any:
    """构造审批恢复用的 ``Command(resume=<decision>)``；无可消费决策时返回 None。

    ``ApprovalService.consume_resume`` 以 ``WHERE resumed_at IS NULL`` 原子认领，
    因此 at-least-once 重投递 / 多 worker 并发恢复时**只有一个**能拿到决策并真正
    恢复执行；其余返回 None，本次不碰 run 状态。

    返回 None 的三种情况：审批仍在 PENDING 未过期 / 已被他人消费 / 该 run 根本
    没有审批记录。前两种是正常等待，第三种说明状态机被外部改坏（保守不动）。
    """
    try:
        from core.hitl.approval_service import get_approval_service

        svc_approval = get_approval_service()
        decision = svc_approval.consume_resume(run_id)
        if decision is None:
            # Issue #14 崩溃窗口恢复：决策可能已被上一次执行消费，但 worker 在
            # ``mark_resumed_running`` 之前崩溃，run 仍停在 WAITING_APPROVAL。
            # 审批记录是终态且被保留，因此可只读重建 payload；重复恢复由
            # ``mark_resumed_running`` 的 CAS 与 side-effect ledger（
            # ``run_id:approval:{approval_id}``）双保险兜底，不会重复执行高风险写。
            decision = svc_approval.peek_resume(run_id)
            if decision is not None:
                logger.warning(
                    "审批决策此前已被消费但 run 未离开 WAITING_APPROVAL，"
                    "按 Issue #14 恢复窗口重建载荷 run_id=%s approval=%s",
                    run_id,
                    decision.get("approval_id"),
                )
    except Exception as e:  # pragma: no cover - 审批服务不可用时不误恢复
        logger.error(
            "读取审批决策失败 run_id=%s err=%s（不恢复，保持等待）",
            run_id,
            type(e).__name__,
        )
        return None
    if decision is None:
        return None
    try:
        from langgraph.types import Command
    except Exception:  # pragma: no cover - langgraph 必有 Command
        return None
    logger.info(
        "审批决策已消费 run_id=%s action=%s decision=%s approval=%s",
        run_id,
        decision.get("action"),
        decision.get("decision"),
        decision.get("approval_id"),
    )
    return Command(resume=decision)


async def _park_for_approval(
    svc: RunService, run_id: str, result: Any, *, expected_worker_id: str | None = None
) -> str:
    """RUNNING -> WAITING_APPROVAL：图挂起等人工决策。

    刻意**不算成功也不算失败**：既不 ``mark_succeeded``（副作用还没发生）也不进
    ``_handle_failure``（这不是失败，不该消耗 retry / 进 DLQ）。WAITING_APPROVAL
    是非终态，审批 API 决策后会重新 dispatch 该 run。

    ownership 丢失时同样只是读回当前状态：旧 worker 没有资格把新 owner 的 run
    挂起，也**不**因此把自己记成失败。
    """
    interrupt_payload = None
    if isinstance(result, dict):
        items = result.get("__interrupt__") or []
        if items:
            first = items[0]
            interrupt_payload = getattr(first, "value", None)
    try:
        svc.mark_waiting_approval(run_id, expected_worker_id=expected_worker_id)
    except RunOwnershipLost as lost:
        logger.warning(
            "挂起审批时 ownership 已丢失，放弃提交 run_id=%s expected_worker=%s current_status=%s",
            run_id,
            lost.expected_worker_id,
            lost.current_status,
        )
        latest = svc.get_run(run_id)
        return str(latest["status"]) if latest else "MISSING"
    except InvalidRunTransition:
        latest = svc.get_run(run_id)
        return str(latest["status"]) if latest else "MISSING"
    metrics.record_run_status(RunStatus.WAITING_APPROVAL.value)
    metrics.record_worker_task("waiting_approval")
    action = (
        (interrupt_payload or {}).get("action") if isinstance(interrupt_payload, dict) else None
    )
    logger.info("高风险操作挂起等待人工审批 run_id=%s action=%s", run_id, action)
    return RunStatus.WAITING_APPROVAL.value


def _runtime_accepts_resume(run_callable: Any) -> bool:
    """注入的 ``runtime.run()`` 是否接受 ``resume_command``。

    签名不可判定时（``**kwargs``、C 函数、mock）一律返回 True：宁可让下游自己
    报错，也不要在**没有**审批要恢复的普通路径上误判。
    """
    import inspect

    try:
        sig = inspect.signature(run_callable)
    except (TypeError, ValueError):
        return True
    for param in sig.parameters.values():
        if param.kind is inspect.Parameter.VAR_KEYWORD:
            return True
        if param.name == "resume_command" and param.kind in (
            inspect.Parameter.KEYWORD_ONLY,
            inspect.Parameter.POSITIONAL_OR_KEYWORD,
        ):
            return True
    return False


def _runtime_accepts_kwarg(run_callable: Any, name: str) -> bool:
    """Whether an injected ``runtime.run()`` accepts a named keyword argument."""
    import inspect

    try:
        sig = inspect.signature(run_callable)
    except (TypeError, ValueError):
        return False
    for param in sig.parameters.values():
        if param.kind is inspect.Parameter.VAR_KEYWORD:
            return True
        if param.name == name and param.kind in (
            inspect.Parameter.KEYWORD_ONLY,
            inspect.Parameter.POSITIONAL_OR_KEYWORD,
        ):
            return True
    return False


def _telemetry_span(name: str, *, attributes: dict[str, Any] | None = None):
    """Resolve the application span helper, with a last-resort no-op fallback.

    Two levels, deliberately. ``core.telemetry`` is the full implementation, but
    it is an ordinary import: if it were missing, syntactically broken, or caught in
    an import cycle, ``from core.telemetry import span`` would raise. This is not
    hypothetical — a diagnostic-only dependency failing to import must not be able
    to fail a business run, which is exactly what "tracing never changes AgentRun
    state, retry, approval or idempotency" requires.

    So the second level lives in ``core.tracing`` and depends on nothing but
    ``contextlib``. The blast radius of "tracing is broken" is then "there is no
    trace" rather than "there is no business".
    """
    try:
        from core.telemetry import span as _span
    except Exception:  # noqa: BLE001 - diagnostics must never break the runtime
        from core.tracing import safe_span as _span
    return _span(name, attributes=attributes)


def _pending_approval_identity(result: Any) -> tuple[str | None, str | None]:
    """Extract ``(approval_id, action)`` from an ``__interrupt__`` payload.

    Reads identifiers and the action name only — never the proposal. A proposal
    carries order numbers, refund amounts and customer identifiers, i.e. exactly
    the content that must not reach a trace backend.
    """
    if not isinstance(result, dict):
        return None, None
    items = result.get("__interrupt__") or []
    if not items:
        return None, None
    payload = getattr(items[0], "value", None)
    if not isinstance(payload, dict):
        return None, None
    approval_id = payload.get("approval_id")
    action = payload.get("action")
    return (str(approval_id) if approval_id else None, str(action) if action else None)


def _record_episode_inspection(svc: RunService, run_id: str, trace_ctx: Any) -> None:
    """Best-effort handoff diagnostics; never pass ledger data to the model."""
    try:
        episode = svc.inspect_task_episode(run_id)
        if episode is None:
            return
        trace_ctx.set_attribute("csai.episode.inspection", episode["next_safe_inspection"])
        trace_ctx.set_attribute("csai.episode.approval_count", len(episode["approvals"]))
        trace_ctx.set_attribute("csai.episode.receipt_count", len(episode["receipts"]))
        trace_ctx.set_attribute("csai.episode.truncated", episode["truncated"])
        trace_ctx.set_attribute("csai.episode.identity_mismatch", episode["identity_mismatch"])
    except Exception:
        # Diagnostics cannot authorize execution or alter retry/approval state.
        logger.debug("task episode inspection unavailable")


def _config():
    from core import config

    return config


async def _publish(event: str, run_id: str, svc: RunService, **payload) -> None:
    """把 run 生命周期事件写入 Redis Stream（观测通道，失败不影响业务）。"""
    publisher = getattr(svc, "event_publisher", None)
    if publisher is None:
        publisher = _shared_event_publisher()
    await publisher.publish(run_id, event, payload)


_shared_publisher: RunEventPublisher | None = None


def _shared_event_publisher() -> RunEventPublisher:
    global _shared_publisher
    if _shared_publisher is None:
        _shared_publisher = RunEventPublisher()
    return _shared_publisher


async def execute_run(
    run_id: str,
    *,
    service: RunService | None = None,
    runtime_provider: RuntimeProvider | None = None,
    dispatcher: Dispatcher | None = None,
    lock_manager: Any = None,
    worker_id: str | None = None,
    task_id: str | None = None,
) -> str:
    """执行一个 AgentRun，返回最终状态字符串。"""
    svc = service or RunService()

    try:
        run = svc.require_run(run_id)
    except RunNotFound:
        logger.warning("execute_run: run 不存在 run_id=%s", run_id)
        return "MISSING"

    status = run["status"]
    if status in {s.value for s in TERMINAL_STATUSES}:
        # application-level 幂等：重复投递终态 run 直接 no-op
        logger.info("execute_run: run=%s 已是终态 %s，跳过", run_id, status)
        return str(status)

    if run.get("trace_id"):
        set_trace_id(run["trace_id"])

    cfg = _config()
    owner = worker_id or _new_worker_id()
    thread_id = run["thread_id"]
    lock_enabled = getattr(cfg, "AGENT_RUN_THREAD_LOCK_ENABLED", True)
    metrics.record_worker_task("started")

    lock = lock_manager
    if lock is None and lock_enabled:
        from .thread_lock import get_thread_lock_manager

        lock = get_thread_lock_manager()

    # Episode-scoped checkpoint namespace, set only when a terminal foreign run
    # left an unfinished checkpoint on this thread (see the admission probe).
    checkpoint_thread_id: str | None = None

    try:
        if lock is not None:
            lock_started = time.perf_counter()
            try:
                acquired = await lock.acquire(
                    thread_id, owner, cfg.AGENT_RUN_THREAD_LOCK_TTL_SECONDS
                )
            except ThreadLockBackendError as e:
                metrics.observe_lock_wait(time.perf_counter() - lock_started)
                logger.warning("thread lock 后端不可用，延迟重调度 run=%s: %s", run_id, e)
                return await _defer(
                    svc,
                    run_id,
                    cfg.AGENT_RUN_THREAD_LOCK_RETRY_DELAY_SECONDS,
                    dispatcher,
                    reason="lock_backend_unavailable",
                )
            metrics.observe_lock_wait(time.perf_counter() - lock_started)
            if not acquired:
                metrics.record_lock_contention()
                logger.info("thread 竞争，延迟重调度 run=%s thread=%s", run_id, thread_id)
                return await _defer(
                    svc,
                    run_id,
                    cfg.AGENT_RUN_THREAD_LOCK_RETRY_DELAY_SECONDS,
                    dispatcher,
                    reason="thread_locked",
                )

            # 同一 thread 串行化（claim 之前）：若该 thread 仍有一个**未完成**的
            # episode 被另一个「活跃」Run（QUEUED/RUNNING/RETRYING，例如崩溃后等待
            # broker/reconciler 恢复的 owner）持有，则本 Run 在 claim 之前 defer。
            #
            # 为什么必须在 claim 之前：defer_run 只在可执行态（QUEUED/RETRYING）
            # 生效且不消耗 attempt；一旦 claim 成 RUNNING 再失败，就会走
            # _handle_failure 递增 attempt。等待一个可恢复的 owner 不是失败。
            #
            # 严格归属检查保留在 invoke_graph_with_resume 作为最后防线：这里只是
            # 把「必然冲突」提前变成「等待」，不删除、不绕过任何身份校验。
            defer_reason: str | None = None
            try:
                # Only probe when the caller injected a runtime provider (the
                # worker always does; dispatch/in-memory callers may not). Never
                # lazily initialise the default ServiceContainer just to probe:
                # that would couple unit/dispatch callers to a full container and
                # is unnecessary — the strict guard still runs later.
                probe_runtime = await runtime_provider() if runtime_provider is not None else None
                probe_graph = (
                    _resolve_probe_graph(probe_runtime, thread_id)
                    if probe_runtime is not None
                    else None
                )
                if probe_graph is not None:
                    from .bootstrap import episode_pending_owner

                    owner_run_id = await episode_pending_owner(
                        probe_graph,
                        {"configurable": {"thread_id": thread_id}},
                        run_id,
                    )
                    if owner_run_id:
                        owner_row = svc.get_run(owner_run_id)
                        if owner_row is not None and owner_row["status"] in {
                            RunStatus.QUEUED.value,
                            RunStatus.RUNNING.value,
                            RunStatus.RETRYING.value,
                            # A legally parked approval is NOT terminal: its
                            # episode may still execute after a human decision.
                            # Serialize the thread (bounded by approval TTL /
                            # reconciler) instead of isolating or cleaning it.
                            RunStatus.WAITING_APPROVAL.value,
                        }:
                            defer_reason = "thread_episode_busy"
                            logger.info(
                                "thread episode busy: defer run=%s thread=%s owner=%s",
                                run_id,
                                thread_id,
                                owner_run_id,
                            )
                        elif owner_row is None or owner_row["status"] in {
                            RunStatus.SUCCEEDED.value,
                            RunStatus.FAILED.value,
                            RunStatus.CANCELLED.value,
                            RunStatus.DEAD_LETTER.value,
                        }:
                            # Terminal episode reconciliation: a terminal run can
                            # never legally resume its unfinished checkpoint, so it
                            # must not permanently poison every later turn on this
                            # thread. We do NOT delete or steal the foreign
                            # checkpoint; the new run executes in an isolated
                            # episode namespace, leaving the old evidence intact.
                            # WAITING_APPROVAL is deliberately excluded upstream
                            # because it is not terminal.
                            checkpoint_thread_id = f"{thread_id}#episode::{run_id}"
                            logger.info(
                                "terminal episode isolated: run=%s thread=%s owner=%s "
                                "owner_status=%s checkpoint_scope=%s",
                                run_id,
                                thread_id,
                                owner_run_id,
                                owner_row["status"] if owner_row else "MISSING",
                                checkpoint_thread_id,
                            )
            except Exception:  # noqa: BLE001 - probe must never block execution
                logger.debug("thread episode pre-check failed run=%s", run_id, exc_info=True)
            # Defer OUTSIDE the probe try: ``_defer`` publishes a retry message and
            # raises ``RetryPublicationError`` when the broker is down. That must
            # escape (never be swallowed) so the run is not silently executed while
            # another run still owns the thread's unfinished episode.
            if defer_reason is not None:
                return await _defer(
                    svc,
                    run_id,
                    cfg.AGENT_RUN_THREAD_LOCK_RETRY_DELAY_SECONDS,
                    dispatcher,
                    reason=defer_reason,
                )

        try:
            resuming_approval = status == RunStatus.WAITING_APPROVAL.value

            # 审批恢复：先把该 run 已决策的审批**原子消费**掉，再决定是否真的恢复。
            # 消费不到（仍在 PENDING 未过期 / 已被别的 worker 消费）就不动 run 状态。
            resume_command = None
            if resuming_approval:
                resume_command = _build_resume_command(run_id)

            # mark_running 语义是「领取」，可能返回 None（他人持有有效 lease）；
            # mark_resumed_running 在重复恢复时也 fail closed 返回 None。显式标注
            # 联合类型，后续 `if running is None` 分支才能正确处理两种来源。
            running: dict[str, Any] | None
            try:
                if resuming_approval and resume_command is not None:
                    # WAITING_APPROVAL -> RUNNING，且**不递增 attempt**
                    # （等待人不是失败，不能消耗 AGENT_RUN_MAX_ATTEMPTS）。
                    running = svc.mark_resumed_running(
                        run_id,
                        worker_id=owner,
                        task_id=task_id,
                        lease_seconds=cfg.AGENT_RUN_LEASE_SECONDS,
                    )
                elif resuming_approval:
                    # 没有可消费的决策：审批仍在等待（或已被他人恢复）。
                    logger.info("run=%s 仍无可消费的审批决策，保持 WAITING_APPROVAL", run_id)
                    return RunStatus.WAITING_APPROVAL.value
                else:
                    running = svc.mark_running(
                        run_id,
                        worker_id=owner,
                        task_id=task_id,
                        lease_seconds=cfg.AGENT_RUN_LEASE_SECONDS,
                    )
            except InvalidRunTransition:
                latest = svc.get_run(run_id)
                return str(latest["status"]) if latest else "MISSING"

            if running is None:
                # mark_running 返回 None 有两种含义，**不能**一律当成「别人持有 lease」：
                #   1. 重复投递：他人持有有效 lease -> 当前状态就是 RUNNING；
                #   2. attempt 预算耗尽：run 已被落 DEAD_LETTER（终态收敛）。
                # 读回真实状态上报，避免把 DEAD_LETTER 报成 RUNNING。
                latest = svc.get_run(run_id)
                current = str(latest["status"]) if latest else "MISSING"
                if current == RunStatus.RUNNING.value:
                    logger.info("run=%s 已由其他 worker 持有 lease，跳过", run_id)
                else:
                    logger.info("run=%s 领取被拒（当前状态 %s），不再执行", run_id, current)
                return current

            exec_started = time.perf_counter()
            metrics.inc_worker_active()
            metrics.inc_run_active()
            with contextlib.suppress(Exception):
                await _publish(
                    EVENT_STARTED,
                    run_id,
                    svc,
                    thread_id=thread_id,
                    status=RunStatus.RUNNING.value,
                    attempt=running.get("attempt"),
                )
            started_at = running.get("started_at")
            queued_at = run.get("queued_at")
            if started_at is not None and queued_at is not None:
                metrics.observe_queue_wait((started_at - queued_at).total_seconds())

            fence_guard = _FenceGuard()
            heartbeat_task = asyncio.create_task(
                _heartbeat_loop(
                    svc,
                    run_id,
                    owner,
                    cfg.AGENT_RUN_LEASE_SECONDS,
                    cfg.AGENT_RUN_HEARTBEAT_SECONDS,
                    lock=lock,
                    thread_id=thread_id,
                    lock_ttl_seconds=cfg.AGENT_RUN_THREAD_LOCK_TTL_SECONDS,
                    guard=fence_guard,
                )
            )
            # 工具级第二道防线在拿到 runtime 之后再安装：真正的 ToolRegistry 属于
            # ServiceContainer（``runtime.container.tool_registry``），RunService 上
            # 并没有这个属性。过去的提前安装因此恒为空操作。
            tokens = set_run_context(run_id, thread_id, task_id, run.get("user_id"))
            # Lightweight tracing: ONE span per execution attempt, opened after the
            # run context exists so run/thread/task correlation attributes are
            # available, and closed in the ``finally`` below so every exit path
            # closes it — normal return, early return for WAITING_APPROVAL, the
            # exception path, and the heartbeat cancellation.
            #
            # Deliberately opened/closed by hand rather than with a ``with`` block:
            # wrapping the body would re-indent ~70 lines of state-machine code for
            # no behavioural gain, and hand-closing inside the existing ``finally``
            # is exactly as total.
            #
            # The span records outcome only — never the query, never tool arguments.
            # Tracing failures are swallowed inside ``core.telemetry`` and can never
            # change the state machine, retry accounting, approval or idempotency.
            #
            # HITL boundary: this segment and the post-approval resume segment are
            # **not** promised to be one span. A run can sit in WAITING_APPROVAL
            # until its TTL, and the decision arrives in a different request, so the
            # two are separate traces correlated by ``run_id`` / ``approval_id``
            # (see the module docstring of ``core/telemetry.py``).
            _span_cm = _telemetry_span(
                "csai.agent.execute.resume" if resume_command is not None else "csai.agent.execute",
                attributes={
                    "csai.run_id": run_id,
                    "csai.thread_id": thread_id,
                    "csai.task_id": task_id,
                    "csai.retry_attempt": (running or {}).get("attempt"),
                    **({"csai.resumed": True} if resume_command is not None else {}),
                },
            )
            trace_ctx = _span_cm.__enter__()
            fence_registry: Any = None
            try:
                if resuming_approval or int(running.get("attempt") or 0) > 1:
                    await asyncio.to_thread(_record_episode_inspection, svc, run_id, trace_ctx)
                if runtime_provider is None:
                    from .bootstrap import get_default_runtime

                    runtime_provider = get_default_runtime
                runtime = await runtime_provider()
                # 第二道防线必须装在 agent 真正使用的 registry 上：先解析 runtime
                # 的 container，而不是依赖 RunService 上并不存在的属性。
                fence_registry = _install_execution_fence(
                    svc,
                    run_id,
                    owner,
                    fence_guard,
                    registry=_resolve_tool_registry(runtime, svc),
                )
                run_kwargs: dict[str, Any] = {
                    "thread_id": thread_id,
                    "query": run["query"],
                    "user_id": run.get("user_id"),
                }
                if resume_command is not None:
                    # 只在**确实要恢复审批**时才传该 kwarg：``runtime_provider`` 是
                    # 公开注入点，既有实现（测试替身 / 自定义 runtime）普遍按固定
                    # 签名实现 run()，无条件多传会让所有普通执行都 TypeError。
                    if not _runtime_accepts_resume(runtime.run):
                        # 静默忽略会把「审批已决策」吞掉：图永远不恢复，run 卡在
                        # WAITING_APPROVAL。宁可响亮失败（走 permanent -> DLQ 可观测）。
                        raise TypeError(
                            "注入的 runtime.run() 不支持 resume_command；"
                            "无法恢复人工审批（human-in-the-loop 需要该参数支持）"
                        )
                    run_kwargs["resume_command"] = resume_command
                if checkpoint_thread_id is not None:
                    # Only pass the isolated namespace when the injected runtime
                    # explicitly supports it. The production AgentRuntime does;
                    # a fixed-signature test runtime keeps the strict guard and
                    # fails closed rather than silently writing to the base thread.
                    if not _runtime_accepts_kwarg(runtime.run, "checkpoint_thread_id"):
                        raise TypeError(
                            "terminal foreign episode requires an isolated checkpoint "
                            "namespace, but the injected runtime.run() does not accept "
                            "checkpoint_thread_id"
                        )
                    run_kwargs["checkpoint_thread_id"] = checkpoint_thread_id
                # 协作式 fencing：ownership 丢失时取消图执行（见 ``_FenceGuard``）。
                _run_task = asyncio.create_task(
                    runtime.run(**run_kwargs), name="agent-run-execution"
                )
                result = await _supervise_execution(_run_task, fence_guard)
            except ExecutionFenced as fenced:
                # 执行到一半发现 ownership 已丢失：图已被 fencing 取消。
                # **不写任何终态** —— 本 worker 已无权写（owner CAS 也会拒绝）。
                # 交给持有执行权的 worker 或 reconciler 收敛；这里读回当前状态返回。
                logger.warning(
                    "ownership 丢失，已取消图执行且不提交终态 run_id=%s reason=%s",
                    run_id,
                    fenced.reason,
                )
                latest = svc.get_run(run_id)
                return str(latest["status"]) if latest else "MISSING"
            except Exception as e:
                error_type = classify_exception(e)
                error_code = type(e).__name__
                error_message = safe_error_message(e)
                with contextlib.suppress(Exception):
                    trace_ctx.set_attribute("csai.error_type", error_type)
                    trace_ctx.set_attribute("csai.error_code", error_code)
                logger.error(
                    "AgentRun 执行失败 run_id=%s type=%s code=%s",
                    run_id,
                    error_type,
                    error_code,
                )
                return await _handle_failure(
                    svc,
                    run_id,
                    error_type=error_type,
                    error_code=error_code,
                    error_message=error_message,
                    dispatcher=dispatcher,
                    cfg=cfg,
                    worker_id=owner,
                )
            else:
                if _awaiting_approval(result):
                    # 图挂在 interrupt 上等人工：不是成功，也不是失败。
                    # 转入 WAITING_APPROVAL（非终态），等审批 API 决策后 dispatch。
                    #
                    # tracing 边界：这一段与"审批后的恢复"**不**承诺是同一个 span。
                    # OTel context 不跨进程/跨长时间自动保持，run 可能在
                    # WAITING_APPROVAL 停留到 TTL。两段各自成 trace，通过
                    # run_id / approval_id 关联。
                    with contextlib.suppress(Exception):
                        trace_ctx.set_attribute("csai.run_status", RunStatus.WAITING_APPROVAL.value)
                        _approval_id, _risk = _pending_approval_identity(result)
                        if _approval_id:
                            trace_ctx.set_attribute("csai.approval_id", _approval_id)
                        trace_ctx.set_attribute("csai.risk_level", "high")
                    return await _park_for_approval(svc, run_id, result, expected_worker_id=owner)
                if _approved_write_failed(result):
                    # Approval was already consumed and the downstream write may
                    # have partially completed. Never report SUCCEEDED, and do
                    # not auto-replay an ambiguous external write. Operations
                    # must reconcile the ledger / ERP before reattempting.
                    return await _handle_failure(
                        svc,
                        run_id,
                        error_type="permanent",
                        error_code="ApprovedSideEffectFailed",
                        error_message="Approved tool execution failed or is unconfirmed",
                        dispatcher=dispatcher,
                        cfg=cfg,
                        worker_id=owner,
                    )
                try:
                    svc.mark_succeeded(run_id, result, expected_worker_id=owner)
                except RunOwnershipLost as lost:
                    # 已被接管：这次执行的结果不再有权提交。读回当前状态退出，
                    # 绝不 mark_failed —— ownership 丢失不是业务失败。
                    #
                    # 这里返回**正常状态**（而不是抛异常），Celery 因此会 ACK，broker
                    # 不再投递该 run。若新 owner 尚未出现（只是本 worker 的 lease 过期），
                    # 该 run 就是「没有任何机制会再碰它」的孤儿——由 reconciler 扫描
                    # 过期 lease 的 RUNNING 收敛（见 ``runtime/retry.py``）。
                    metrics.record_ownership_lost_commit()
                    logger.warning(
                        "提交成功时 ownership 已丢失，放弃提交 run_id=%s "
                        "expected_worker=%s current_status=%s current_worker=%s",
                        run_id,
                        lost.expected_worker_id,
                        lost.current_status,
                        lost.current_worker_id,
                    )
                    latest = svc.get_run(run_id)
                    return str(latest["status"]) if latest else "MISSING"
                with contextlib.suppress(Exception):
                    trace_ctx.set_attribute("csai.run_status", RunStatus.SUCCEEDED.value)
                    trace_ctx.set_attribute(
                        "csai.duration_ms",
                        round((time.perf_counter() - exec_started) * 1000, 2),
                    )
                with contextlib.suppress(Exception):
                    await _publish(
                        EVENT_COMPLETED,
                        run_id,
                        svc,
                        thread_id=thread_id,
                        status=RunStatus.SUCCEEDED.value,
                        attempt=running.get("attempt"),
                        duration_seconds=round(time.perf_counter() - exec_started, 3),
                    )
                metrics.record_run_status(RunStatus.SUCCEEDED.value)
                metrics.record_worker_task("succeeded")
                logger.info("AgentRun 执行成功 run_id=%s", run_id)
                return RunStatus.SUCCEEDED.value
            finally:
                _clear_execution_fence(fence_registry, run_id)
                reset_run_context(tokens)
                heartbeat_task.cancel()
                with contextlib.suppress(asyncio.CancelledError, Exception):
                    await heartbeat_task
                metrics.observe_run_duration(time.perf_counter() - exec_started)
                metrics.dec_worker_active()
                metrics.dec_run_active()
                # Close the execution span last, so its duration covers the graph
                # run. Never let a tracing problem escape into the state machine.
                with contextlib.suppress(Exception):
                    _span_cm.__exit__(None, None, None)
        finally:
            if lock is not None:
                with contextlib.suppress(ThreadLockBackendError):
                    await lock.release(thread_id, owner)
    except RetryPublicationError:
        # 重试消息投递失败：run 已经在 RETRYING/QUEUED 等一条**不会到来**的消息。
        # 这里绝不能把它改成 FAILED（那会丢掉一次合法重试机会）。
        #
        # 刻意**不**把异常逃逸当成「broker 会重新投递」：实测（Celery 5.6.3 +
        # 真实 Redis）普通异常与 RetryPublicationError 都落在
        # ``Request.on_failure`` 的 ``reject(requeue=False)`` 分支——消息被丢弃，
        # 不重投。所以真正的恢复来自数据库里的 AgentRun + 周期 reconciler
        # （beat_schedule -> runtime.reconcile_stuck_runs）。
        # 本分支仍然 raise：它让「这次投递失败了」在 worker 日志与 task-failed
        # 事件里可见，而不是静默成功返回——但它**不是**恢复手段。
        logger.error(
            "重试投递失败，run 交由周期 reconciler 恢复（本次消息会被丢弃）: run_id=%s",
            run_id,
        )
        metrics.record_retry_publication_failure()
        raise
    except Exception as e:  # pragma: no cover - 未预期错误：标记失败避免卡死
        logger.error(
            "execute_run 未预期异常 run_id=%s: %s",
            run_id,
            type(e).__name__,
            exc_info=True,
        )
        # 「run 停在 RETRYING/QUEUED 却没有任何消息会来」时**不能**记成 FAILED：
        # run 仍在合法退避中，记 FAILED 会丢掉一次合法重试机会；而记成功则会让
        # 没有任何人知道它滞留了。
        #
        # 注意 Celery 对普通异常一律 reject(requeue=False)（消息丢弃、不重投），
        # 逃逸与否都不改变这一点——之前的实现把「逃逸 -> broker 重投」当成恢复
        # 手段，那个前提是错的。恢复由周期 reconciler 完成；这里只负责不写错状态。
        stranded = False
        with contextlib.suppress(Exception):
            latest = svc.get_run(run_id)
            if latest is not None and latest["status"] == RunStatus.RUNNING.value:
                try:
                    svc.mark_failed(
                        run_id,
                        error_code=type(e).__name__,
                        error_message=safe_error_message(e),
                        error_type="permanent",
                        expected_worker_id=owner,
                    )
                    metrics.record_worker_task("failed")
                except RunOwnershipLost as lost:
                    # 已被接管：不能把新 owner 的 run 写成 FAILED，也不记失败。
                    return await _abandon_on_ownership_lost(svc, run_id, lost, owner)
            elif latest is not None and latest["status"] in (
                RunStatus.RETRYING.value,
                RunStatus.QUEUED.value,
            ):
                stranded = True
                logger.error(
                    "run 停在 %s 但没有待执行投递，交由周期 reconciler 恢复: run_id=%s",
                    latest["status"],
                    run_id,
                )
        if stranded:
            metrics.record_retry_publication_failure()
            raise
        return RunStatus.FAILED.value


async def _abandon_on_ownership_lost(
    svc: RunService, run_id: str, lost: RunOwnershipLost, owner: str | None
) -> str:
    """失去所有权后的唯一动作：读回当前状态并退出。

    刻意**不**做任何状态写入：不 mark_failed、不 mark_retrying、不进 DLQ、
    不发布重试消息、不消耗 attempt。另一个 worker 已经拥有执行权，把
    「我不是 owner 了」记成业务失败会污染它正在跑的 run。

    只记录 bounded warning：run_id / expected_worker_id / current_status /
    current_worker_id。**不含** query、result、tool args 或任何用户数据。
    """
    logger.warning(
        "ownership 已丢失，放弃本次状态提交（不记失败、不重试、不进 DLQ）"
        " run_id=%s expected_worker=%s current_status=%s current_worker=%s",
        run_id,
        lost.expected_worker_id,
        lost.current_status,
        lost.current_worker_id,
    )
    latest = svc.get_run(run_id)
    return str(latest["status"]) if latest else "MISSING"


async def _handle_failure(
    svc: RunService,
    run_id: str,
    *,
    error_type: str,
    error_code: str,
    error_message: str,
    dispatcher: Dispatcher | None,
    cfg: Any,
    worker_id: str | None = None,
) -> str:
    run = svc.get_run(run_id)
    if run is None:
        return "MISSING"
    if run["status"] != RunStatus.RUNNING.value:
        # 并发变化（终态/接管）：不再按本次失败处理
        return str(run["status"])

    attempt = int(run["attempt"])
    max_attempts = int(run["max_attempts"])

    if not is_retryable(error_type):
        try:
            svc.mark_failed(
                run_id,
                error_code=error_code,
                error_message=error_message,
                error_type=error_type,
                expected_worker_id=worker_id,
            )
        except RunOwnershipLost as lost:
            # 已被接管：旧 worker 无权把新 owner 的 run 写成 FAILED。
            return await _abandon_on_ownership_lost(svc, run_id, lost, worker_id)
        except InvalidRunTransition:
            pass
        with contextlib.suppress(Exception):
            await _publish(
                EVENT_FAILED,
                run_id,
                svc,
                attempt=attempt,
                error_code=error_code,
                error_type=error_type,
                reason="permanent",
            )
        metrics.record_run_status(RunStatus.FAILED.value)
        metrics.record_run_failure()
        metrics.record_worker_task("failed")
        logger.info("AgentRun permanent 失败 run_id=%s attempt=%s", run_id, attempt)
        return RunStatus.FAILED.value

    if attempt >= max_attempts:
        try:
            svc.mark_dead_letter(
                run_id,
                error_code=error_code,
                error_message=error_message,
                error_type=error_type,
                worker_id=worker_id,
                expected_worker_id=worker_id,
            )
        except RunOwnershipLost as lost:
            return await _abandon_on_ownership_lost(svc, run_id, lost, worker_id)
        except InvalidRunTransition:
            pass
        with contextlib.suppress(Exception):
            await _publish(
                EVENT_FAILED,
                run_id,
                svc,
                attempt=attempt,
                max_attempts=max_attempts,
                error_code=error_code,
                error_type=error_type,
                reason="dead_letter",
            )
        metrics.record_dead_letter()
        metrics.record_run_status(RunStatus.DEAD_LETTER.value)
        metrics.record_run_failure()
        metrics.record_worker_task("failed")
        logger.warning(
            "AgentRun retry 用尽 -> DEAD_LETTER run_id=%s attempt=%s/%s",
            run_id,
            attempt,
            max_attempts,
        )
        return RunStatus.DEAD_LETTER.value

    delay = compute_backoff(
        attempt - 1,
        base_delay=cfg.AGENT_RUN_RETRY_BASE_DELAY,
        max_delay=cfg.AGENT_RUN_RETRY_MAX_DELAY,
        jitter=cfg.AGENT_RUN_RETRY_JITTER,
    )
    try:
        svc.mark_retrying(
            run_id,
            delay_seconds=delay,
            error_type=error_type,
            error_code=error_code,
            error_message=error_message,
            expected_worker_id=worker_id,
        )
    except RunOwnershipLost as lost:
        # 关键：ownership 丢失**不**发布重试消息。否则新 owner 正在执行，
        # 旧 worker 又投一条 retry，会凭空多出一次执行与一次 attempt 消耗。
        return await _abandon_on_ownership_lost(svc, run_id, lost, worker_id)
    except InvalidRunTransition:
        latest = svc.get_run(run_id)
        return latest["status"] if latest else RunStatus.FAILED.value
    with contextlib.suppress(Exception):
        await _publish(
            EVENT_RETRY,
            run_id,
            svc,
            attempt=attempt,
            max_attempts=max_attempts,
            error_code=error_code,
            error_type=error_type,
            reason="transient",
        )
    metrics.record_retry()
    metrics.record_run_status(RunStatus.RETRYING.value)
    metrics.record_worker_task("retrying")
    logger.info(
        "AgentRun transient 失败 -> RETRYING run_id=%s attempt=%s/%s delay=%.2fs",
        run_id,
        attempt,
        max_attempts,
        delay,
    )
    await _call_dispatcher(dispatcher, run_id, delay)
    return RunStatus.RETRYING.value


async def _defer(
    svc: RunService,
    run_id: str,
    delay: float,
    dispatcher: Dispatcher | None,
    *,
    reason: str = "contention",
) -> str:
    svc.defer_run(run_id, delay_seconds=delay)
    await _call_dispatcher(dispatcher, run_id, delay)
    latest = svc.get_run(run_id)
    return latest["status"] if latest else "MISSING"


class RetryPublicationError(RuntimeError):
    """延迟重试的**投递失败**：run 已经进入 RETRYING/QUEUED，但消息没发出去。

    这是一个**必须让异常逃逸**的错误：只要吞掉它并正常返回，Celery 就会把本次任务
    当作成功 ACK，而队列里又没有替代消息，run 会永远停在 RETRYING（既不会重跑，
    也不会失败）。

    注意（实测的 broker 语义，见
    ``tests/integration/runtime/test_celery_delivery_semantics.py``）：异常逃逸
    **不会**让 Redis broker 重新投递——普通异常走 ``reject(requeue=False)``，消息
    被丢弃。因此逃逸的作用是**避免把失败伪装成成功 ACK**；真正的恢复闭环是
    「数据库 AgentRun + 周期 reconciler / 租约到期接管」，不是 broker 重投。
    """


async def _call_dispatcher(dispatcher: Dispatcher | None, run_id: str, countdown: float) -> None:
    """投递重试消息。失败时抛 :class:`RetryPublicationError`（不得静默 ACK）。"""
    if dispatcher is None:
        from .dispatch import dispatch_run

        dispatcher = dispatch_run
    try:
        if countdown and countdown > 0:
            try:
                await dispatcher(run_id, countdown=countdown)
                return
            except TypeError:
                # dispatcher 不接受 countdown：退回无延迟投递（这不是投递失败）
                pass
        await dispatcher(run_id)
    except Exception as e:
        raise RetryPublicationError(
            f"重试投递失败 run_id={run_id} countdown={countdown}: {type(e).__name__}"
        ) from e


class ExecutionFenced(RuntimeError):
    """执行过程中 ownership 丢失，图已被 fencing 取消。

    不是业务失败：本次执行无权提交任何终态，正确处置是**什么都不写**，让持有执行权
    的 worker（或 reconciler）收敛这个 run。因此 ``execute_run`` 捕获它后返回当前
    状态，而不是 ``mark_failed``。

    刻意**不**继承 ``runtime.errors.AgentRunError``：分类器会把它当成 transient 并
    走 ``mark_retrying``，而「我已经没有执行权」与「本次执行失败」是两回事——前者
    不该消耗重试预算，也不该由本 worker 写任何状态。
    """

    def __init__(self, reason: str | None = None):
        self.reason = reason
        super().__init__(f"执行被 fencing 取消（ownership 已丢失）: {reason}")


class _FenceGuard:
    """执行期 fencing：ownership 丢失时**取消**正在跑的图。

    为什么需要它
    ------------
    owner CAS 只约束「能不能提交 AgentRun 状态」，不约束「还在不在执行」。
    ``_heartbeat_loop`` 在 ``renewed is False``（lease 已被接管）时直接 return，
    而与它并行的 ``await runtime.run(...)`` 没有任何东西去取消它——于是失去执行权的
    worker 继续跑图、继续写 checkpoint、继续调用工具。把「无法提交状态」当成
    「不再执行」是一个真实的错误结论。

    本 guard 是现有架构内**协作式取消**：不引入新组件、新协议或 fencing token，
    只是把心跳的失效信号接到图执行的任务上。

    明确**不能**做到的事（不要把它说成完全修复）
    ------------------------------------------
    - 无法回收「取消之前已经发出」的外部调用。取消是协作式的：如果外部写已经在飞行，
      它仍可能落地。A1（重放稳定操作身份）+ A2（claim 租约与归属校验）把这类重复的
      概率压到很低，但**不能**归零。
    - 无法阻止 ``side_effect=False`` 却实际写外部系统的工具：那类工具本来就不受
      ledger 治理，仓库无法证明它们安全。
    - 无法阻止 checkpoint 并发写：一个已经进入图节点内部的 worker 仍可能在被取消
      前写入 checkpoint。LangGraph checkpointer 的并发语义由框架保证，本仓库不额外
      加锁。
    - 无法对抗「卡在 C 扩展 / 同步阻塞调用」的执行：那种情况下 asyncio 的取消无法
      在该调用返回前生效（受 ``AGENT_RUN_TASK_TIME_LIMIT`` 硬时间上限兜底）。

    因此它是「把窗口收窄并可观测」，不是 fencing token 的等价物。
    """

    def __init__(self) -> None:
        self._lost = asyncio.Event()
        self._reason: str | None = None

    @property
    def ownership_lost(self) -> bool:
        return self._lost.is_set()

    @property
    def reason(self) -> str | None:
        return self._reason

    def signal_ownership_lost(self, reason: str) -> None:
        """由心跳循环调用：ownership 已失效，执行必须停止。"""
        self._reason = reason
        self._lost.set()

    async def wait(self) -> None:
        """等待 ownership 丢失；未丢失时永不返回。

        supervision 协程用它与图执行赛跑；`asyncio.wait` 的 FIRST_COMPLETED 让两者
        谁先完成都立刻返回，不引入额外延迟。
        """
        await self._lost.wait()

    async def cancel_execution(self, task: asyncio.Task[Any]) -> None:
        """取消图执行任务并等待它真正停下（而不是只发出取消信号）。"""
        if task.done():
            return
        task.cancel()
        with contextlib.suppress(asyncio.CancelledError, Exception):
            await task


def _resolve_tool_registry(runtime: Any, svc: RunService) -> Any:
    """找到 **agent 实际使用** 的 ToolRegistry。

    生产构造是 ``AgentRuntime -> ServiceContainer.tool_registry``；agent 在
    ``core/container.py`` 里从同一个容器拿到它。``RunService`` 本身不持有 registry
    （它只管理状态），因此过去 ``getattr(svc, "tool_registry", None)`` 恒为 None，
    fence 从未在真实 worker 路径安装过。
    """
    container = getattr(runtime, "container", None)
    registry = getattr(container, "tool_registry", None)
    if registry is not None:
        return registry
    return getattr(svc, "tool_registry", None)


def _install_execution_fence(
    svc: RunService,
    run_id: str,
    worker_id: str,
    guard: _FenceGuard,
    *,
    registry: Any = None,
) -> Any:
    """把「是否仍有执行权」装进**实际** ToolRegistry（工具级第二道防线）。

    判定复用与状态提交**完全相同**的谓词（``heartbeat`` = owner 匹配 + lease 未过期），
    所以工具看到的「我还有没有执行权」与提交时看到的是同一个事实，不会出现两套标准。

    判定失败（数据库异常）一律视为**没有执行权**（fail-closed）：宁可拒绝一次写操作，
    也不在无法确认所有权时发起外部写。

    返回被安装的 registry（供 finally 清理）；找不到 registry 时返回 None，并记录
    可观测告警而不是静默假装已启用。
    """
    registry = registry if registry is not None else getattr(svc, "tool_registry", None)
    if registry is None:
        logger.warning(
            "未找到 ToolRegistry，工具级 execution fence 未安装 run_id=%s worker=%s",
            run_id,
            worker_id,
        )
        return None
    if not hasattr(registry, "set_execution_fence") and not hasattr(
        registry, "set_run_execution_fence"
    ):
        logger.warning(
            "ToolRegistry 不支持 execution fence，第二道防线未安装 run_id=%s type=%s",
            run_id,
            type(registry).__name__,
        )
        return None

    def _owns_execution() -> bool:
        if guard.ownership_lost:
            return False
        try:
            return svc.owns_execution(run_id, worker_id=worker_id)
        except Exception:  # noqa: BLE001 - 无法确认即视为没有执行权
            return False

    if hasattr(registry, "set_run_execution_fence"):
        registry.set_run_execution_fence(run_id, _owns_execution)
    else:  # 兼容只实现全局槽位的旧 protocol/test double
        registry.set_execution_fence(_owns_execution)
    return registry


def _clear_execution_fence(registry: Any, run_id: str) -> None:
    """清理本 run 的 fence（避免闭包/谓词泄漏到后续执行）。"""
    if registry is None:
        return
    try:
        if hasattr(registry, "clear_run_execution_fence"):
            registry.clear_run_execution_fence(run_id)
        elif hasattr(registry, "set_execution_fence"):
            registry.set_execution_fence(None)
    except Exception:  # noqa: BLE001 - 清理失败不得影响 run 的既有结果
        logger.debug("清理 execution fence 失败 run_id=%s", run_id)


async def _supervise_execution(run_task: asyncio.Task[Any], guard: _FenceGuard) -> Any:
    """监督图执行；ownership 丢失时取消它并抛 :class:`ExecutionFenced`。

    返回 ``runtime.run()`` 的**返回值**，不是 task —— 把 task 当结果传给
    ``mark_succeeded`` 会让 JSON 序列化失败（Task 不可序列化）。

    异常语义：

    - 图自己抛错 -> 原样传播，调用方既有的错误分类路径不变；
    - ownership 丢失 -> 抛 ``ExecutionFenced``，调用方**不写任何终态**（它已无权写）。
    """

    async def _watch() -> None:
        await guard.wait()
        metrics.record_ownership_lost_execution()
        logger.warning("ownership 已丢失，取消图执行 reason=%s", guard.reason)
        await guard.cancel_execution(run_task)

    watcher = asyncio.create_task(_watch(), name="run-fence-supervisor")
    try:
        await asyncio.wait({run_task, watcher}, return_when=asyncio.FIRST_COMPLETED)
        # 判定**必须看 fence 信号，不能看 `run_task in done`**：watcher 是先取消
        # 图、再返回的，所以它返回时 `run_task` 通常也已经在 done 集合里。此时按
        # 成员关系分支会走 `run_task.result()`，而那正是被取消的任务 —— 抛出的
        # `CancelledError` 会一路逃出 `execute_run`（它不是 `ExecutionFenced`，
        # 也不属于 `Exception`），把「失去执行权」变成一次未处理取消。
        if guard.ownership_lost:
            raise ExecutionFenced(guard.reason)
        return run_task.result()
    finally:
        watcher.cancel()
        with contextlib.suppress(asyncio.CancelledError, Exception):
            await watcher


_THREAD_LOCK_LOSS_THRESHOLD = 2


async def _heartbeat_loop(
    svc: RunService,
    run_id: str,
    worker_id: str,
    lease_seconds: float,
    interval: float,
    *,
    lock: Any = None,
    thread_id: str | None = None,
    lock_ttl_seconds: float | None = None,
    guard: _FenceGuard | None = None,
) -> None:
    """执行期间续租：同时维护 DB ownership lease 与 Redis thread lock TTL。

    两层租约含义不同：
      - DB ``lease_expires_at`` 决定「谁有权把 run 标为 RUNNING/接管」；
      - Redis thread lock TTL 决定「谁有权执行同一条 LangGraph state lineage」。

    只续 DB 不续 Redis 时，长执行会在图跑完之前丢掉 thread lock，另一个 worker
    就能进入同一条 state lineage——这正是需要避免的并发写。失去锁后本 worker 不
    再静默继续：记录指标与告警日志，交由 lease 语义收口。

    续租失败**不得**终止循环
    ------------------------
    早期实现只捕获 ``ThreadLockBackendError`` 与 ``CancelledError``。于是 ``heartbeat()``
    抛出任何瞬时数据库异常（连接重置、序列化失败、一次超时）时，异常会穿出协程、
    续租就此**永久停止**，而调用方在 ``finally`` 里
    ``suppress(asyncio.CancelledError, Exception)`` 地 await 它，于是异常连日志都不会有。

    后果不是「这次没续上」，而是确定的活性缺陷：worker 继续把图跑完，lease 过期后
    它的 ``mark_succeeded`` 被 owner CAS 正确拒绝，任务正常返回被 ACK，
    而没有任何机制会再投递这个 run——它永久停在 RUNNING。

    因此这里按轮次隔离异常：记录有界告警后**继续下一轮**。真正的失效信号是
    ``renewed is False``（lease 已被接管），那才 return。
    """
    consecutive_errors = 0
    thread_lock_failures = 0
    try:
        while True:
            await asyncio.sleep(max(1.0, interval))
            # lock 续租独立于 DB 续租：DB 抖动不该顺带丢掉 thread lock。
            if lock is not None and thread_id is not None and lock_ttl_seconds is not None:
                try:
                    ok = await lock.refresh(thread_id, worker_id, lock_ttl_seconds)
                except ThreadLockBackendError as e:
                    ok = False
                    logger.warning(
                        "thread lock 续租失败 run_id=%s thread=%s: %s",
                        run_id,
                        thread_id,
                        type(e).__name__,
                    )
                except Exception as e:  # noqa: BLE001 - 后端异常按续租失败计入
                    ok = False
                    logger.warning(
                        "thread lock 续租异常 run_id=%s thread=%s: %s",
                        run_id,
                        thread_id,
                        type(e).__name__,
                    )
                metrics.record_thread_lock_renewed(bool(ok))
                if ok:
                    if thread_lock_failures:
                        logger.info(
                            "thread lock 续租已恢复 run_id=%s after=%s",
                            run_id,
                            thread_lock_failures,
                        )
                    thread_lock_failures = 0
                else:
                    thread_lock_failures += 1
                    logger.warning(
                        "thread lock 续租失败（可能已被接管/过期）run_id=%s thread=%s consecutive=%s",
                        run_id,
                        thread_id,
                        thread_lock_failures,
                    )
                    if thread_lock_failures >= _THREAD_LOCK_LOSS_THRESHOLD:
                        reason = "thread lock 续租连续失败：可能已被接管或后端不可用"
                        if guard is not None:
                            guard.signal_ownership_lost(reason)
                        logger.error(
                            "thread lock 已确认丢失，停止续租并终止执行 run_id=%s thread=%s",
                            run_id,
                            thread_id,
                        )
                        return

            try:
                renewed = svc.heartbeat(run_id, worker_id=worker_id, lease_seconds=lease_seconds)
            except Exception as e:  # noqa: BLE001 - 续租失败必须继续下一轮
                consecutive_errors += 1
                metrics.record_worker_heartbeat_error()
                logger.warning(
                    "lease 续租异常，继续重试 run_id=%s consecutive=%s err=%s",
                    run_id,
                    consecutive_errors,
                    type(e).__name__,
                )
                continue

            if consecutive_errors:
                logger.info("lease 续租已恢复 run_id=%s after=%s", run_id, consecutive_errors)
            consecutive_errors = 0
            metrics.record_worker_heartbeat(bool(renewed))
            if not renewed:
                # lease 已被接管 / 已失效：停止续租，不与新 owner 竞争，
                # 并**通知执行中的图停下**（否则旧 worker 会继续跑图、写 checkpoint、
                # 调用工具——owner CAS 只保护状态提交，不保护执行）。
                if guard is not None:
                    guard.signal_ownership_lost("lease 续租被拒：已被接管或已过期")
                return
    except asyncio.CancelledError:
        return
