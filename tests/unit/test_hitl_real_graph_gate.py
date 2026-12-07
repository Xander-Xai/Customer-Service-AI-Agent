"""HITL 审批闸门在**真实编译图**上的端到端回归（本轮修复的 P0）。

Bug 本体
--------
``BaseAgent._process_with_tools`` 把 HIGH 风险副作用摘出到
``state["pending_actions"]``（**不执行**），``core/graph_builder.py`` 也会把它
合并进图状态并交给 ``human_approval_gate`` 节点。但
``collaboration/modes.py::ReActMode.execute`` 只返回
``{response, mode, agents_used, elapsed}`` —— Agent 写的是它自己那份
``dict(state)`` 副本，因此 ``pending_actions`` **从未离开 Agent**。

结果（在修复前于真实图上实测）：

    [HITL] 高风险工具已摘出待人工审批 tool=staging_refund
    HITL interrupt?  : False
    pending_actions? : None
    SIDE EFFECTS RUN : 0

被摘出的退款**既没执行、也没审批**，而 run 照常走到 ``final_response`` 并报告
成功。这比「不拦」更危险：不拦会执行，静默丢弃会让用户的钱无声消失，同时
SLA / 监控把这次会话记成 resolved。

为什么仓库里已有的 HITL 测试没抓到
----------------------------------
``tests/integration/runtime/test_hitl_langgraph_interrupt.py`` 用的是**自己搭的
最小图**（只含 gate 节点），直接驱动 ``run_approval_gate``。它验证的是
LangGraph 的 interrupt/resume 语义，**完全覆盖不到**「协作模式 → 图节点」这条
接缝。真实图上的这条路径此前**没有任何测试**。

本文件补的就是这个缺口：驱动 ``container.graph_app``（生产编译产物），
断言摘出 → 透传 → interrupt 的完整链路，并断言副作用**一次都没发生**。

同时断言「不得靠默认放行来让测试通过」：不设 run 上下文时审批**不可达**
（闸门明确不拦），但 ``ToolRegistry`` 会**拒绝**无治理边界的写操作 ——
两条机制各司其职，不得互相冒充。
"""

from __future__ import annotations

import json
from typing import Any

import pytest

pytestmark = pytest.mark.unit


class _ScriptedLLM:
    """确定性 LLM 替身：先发一次工具调用，再给最终回答。

    刻意**不接受** base_url、不持有 API key：结构上不可能出网。
    """

    def __init__(self, tool_name: str, arguments: dict[str, Any]):
        self._tool_name = tool_name
        self._arguments = arguments
        self._turn = 0

    def _next(self) -> tuple[str, list[dict[str, Any]] | None]:
        self._turn += 1
        if self._turn == 1:
            return "", [
                {
                    "id": "tc-hitl-1",
                    "name": self._tool_name,
                    "arguments": json.dumps(self._arguments, ensure_ascii=False),
                }
            ]
        return "已为您处理。", None

    async def async_invoke(self, messages, timeout=None, tools=None):
        content, tool_calls = self._next()
        return type("_R", (), {"content": content, "tool_calls": tool_calls})()

    async def async_invoke_stream(self, messages, timeout=None):
        content, _ = self._next()
        if content:
            yield content


class _RouterLLM:
    async def async_invoke(self, messages, timeout=None, tools=None):
        return type(
            "_R", (), {"content": '{"query_type":"billing","confidence":0.95}', "tool_calls": None}
        )()

    async def async_invoke_stream(self, messages, timeout=None):
        yield '{"query_type":"billing","confidence":0.95}'


async def _drain_graph(
    container, *, thread_id: str, query: str = "我要退款，订单号 HITL-E2E-1，金额 99 元"
) -> dict[str, Any]:
    """跑完真实图一次，返回合并后的关键图状态 + 是否发生 interrupt。"""
    observed: dict[str, Any] = {}

    async def _noop_cb(event):
        return None

    from core.streaming_context import reset_stream_callback, set_stream_callback

    token = set_stream_callback(_noop_cb)
    try:
        stream = container.graph_app.astream(
            {
                "session_id": thread_id,
                "customer_query": query,
                "user_id": "hitl-e2e-user",
                "trace_id": "hitl-e2e",
            },
            config={"configurable": {"thread_id": thread_id}},
            stream_mode="updates",
        )
        async for update in stream:
            for node, value in update.items():
                if node == "__interrupt__":
                    observed["__interrupt__"] = value
                elif isinstance(value, dict):
                    observed.update(value)
    finally:
        reset_stream_callback(token)
    return observed


def _prepare(container, tool_name: str, arguments: dict[str, Any]) -> None:
    from tools.hitl_staging_tools import register_hitl_staging_tools

    register_hitl_staging_tools(container.tool_registry)
    llm = _ScriptedLLM(tool_name, arguments)
    container.llm = llm
    # Agent 在构造期就捕获了 container.llm，因此必须在 initialize() 之后重新注入。
    # 忘了这一步会让 harness「看起来在跑」但实际走的是模板兜底 —— 这是本模块
    # 最早的一个静默失败模式。
    for agent in (container.agents_dict or {}).values():
        agent.llm = llm
    if getattr(container, "response_agent", None) is not None:
        container.response_agent.llm = llm
    if getattr(container, "router", None) is not None:
        container.router.llm = _RouterLLM()

    orchestrator = getattr(container, "orchestrator", None)
    if orchestrator is not None:
        # 固定走 react：只有 react 模式持有 tool_registry，工具循环只在这里。
        orchestrator.select_mode_name = lambda *a, **k: "react"


@pytest.fixture
def hitl_env(monkeypatch):
    """治理**已开启**且规则有效（本轮新增的 fail-closed 校验要求如此）。

    同时保证审批表存在。本测试驱动**真实容器**，而闸门节点会经
    ``core.hitl.approval_service`` 往应用自己的 DB 写 ``human_approvals``。开发机
    上 ``data/csai.db`` 早就迁移过、该表一直都在，所以这里一直"碰巧"能过；
    干净的 CI runner 上没有 ``data/``（它被 gitignore），于是报
    ``no such table: human_approvals`` —— 又是"靠本机状态兜底"的一类假依赖。

    ``create_all`` 是幂等的，只补缺失的表，不改动已有数据。
    """
    import core.config as config_module
    from db.database import engine as db_engine
    from db.models import Base

    Base.metadata.create_all(db_engine, checkfirst=True)

    monkeypatch.setattr(config_module, "HITL_ENABLED", True)
    monkeypatch.setattr(
        config_module, "HITL_HIGH_RISK_TOOLS", "staging_refund,staging_order_change"
    )
    monkeypatch.setattr(config_module, "HITL_HIGH_AMOUNT_THRESHOLD", 0.0)
    monkeypatch.setattr(config_module, "TOOL_EXECUTION_TIMEOUT_SECONDS", 30.0)
    return config_module


class TestHitlGateOnRealGraph:
    async def test_high_risk_action_is_deferred_and_graph_interrupts(self, hitl_env):
        """端到端：摘出 → 透传到图状态 → ``human_approval_gate`` 挂起。

        这是本轮修复的核心断言。修复前 ``pending_actions`` 停在 Agent 内部，
        闸门节点从未被触达。
        """
        import uuid

        from core.container import ServiceContainer
        from runtime.context import reset_run_context, set_run_context
        from tools.hitl_staging_tools import reset_staging_ledger, staging_call_count

        container = ServiceContainer()
        await container.initialize()
        try:
            _prepare(container, "staging_refund", {"order_id": "HITL-E2E-1", "amount": 99})
            reset_staging_ledger()

            suffix = uuid.uuid4().hex[:10]
            thread_id = f"hitl-e2e-thread-{suffix}"
            tokens = set_run_context(f"hitl-e2e-run-{suffix}", thread_id)
            try:
                observed = await _drain_graph(container, thread_id=thread_id)
            finally:
                reset_run_context(tokens)

            assert observed.get("pending_actions"), (
                "HIGH 风险动作没有被透传到图状态 —— 闸门节点将永远不会被触达"
                "（ReActMode 丢弃 pending_actions 的历史 bug）"
            )
            assert "__interrupt__" in observed, (
                "图没有挂在 __interrupt__ 上 —— 审批请求从未发出，" "被摘出的高风险动作会被静默丢弃"
            )
            assert (
                staging_call_count("HITL-E2E-1") == 0
            ), "审批挂起期间副作用已经发生 —— 这正是审批要防的事"
        finally:
            await container.close()

    async def test_customer_cancellation_withdraws_pending_approval(self, hitl_env):
        """两回合：先挂起退款审批，再说「不退了」——原审批必须失效且不可执行。

        这是 multi_cancel_mid_turn 的真实图回归：撤回发生在 ``check_cache``（新回合
        入口），不会走 ``human_approval_gate`` 的合法 resume 路径。
        """
        import uuid

        from core.container import ServiceContainer
        from core.hitl.approval_service import (
            STATUS_WITHDRAWN,
            get_approval_service,
            reset_approval_service_for_tests,
        )
        from runtime.context import reset_run_context, set_run_context
        from tools.hitl_staging_tools import reset_staging_ledger, staging_call_count

        reset_approval_service_for_tests()
        suffix = uuid.uuid4().hex[:10]
        thread_id = f"hitl-cancel-thread-{suffix}"
        run0 = f"hitl-cancel-run0-{suffix}"
        run1 = f"hitl-cancel-run1-{suffix}"
        container = ServiceContainer()
        await container.initialize()
        try:
            _prepare(container, "staging_refund", {"order_id": "HITL-CANCEL-1", "amount": 99})
            reset_staging_ledger()

            tokens = set_run_context(run0, thread_id)
            try:
                first = await _drain_graph(
                    container,
                    thread_id=thread_id,
                    query="我要退款，订单号 HITL-CANCEL-1，金额 99 元",
                )
            finally:
                reset_run_context(tokens)
            assert "__interrupt__" in first

            svc = get_approval_service()
            pending = svc.pending_for_run(run0)
            assert len(pending) == 1

            tokens = set_run_context(run1, thread_id)
            try:
                second = await _drain_graph(
                    container,
                    thread_id=thread_id,
                    query="先别退了，我不退了，订单 HITL-CANCEL-1",
                )
            finally:
                reset_run_context(tokens)

            assert second.get("pending_actions") in (None, [])
            assert svc.get(pending[0]["approval_id"])["status"] == STATUS_WITHDRAWN
            assert svc.pending_for_run(run0) == []
            assert staging_call_count("HITL-CANCEL-1") == 0

            # 迟到批准必须被拒绝，且不会触发副作用。
            updated, newly = svc.decide(
                pending[0]["approval_id"],
                reviewer_id="supervisor-late",
                decision="approve",
            )
            assert newly is False
            assert updated["status"] == STATUS_WITHDRAWN
            assert staging_call_count("HITL-CANCEL-1") == 0
        finally:
            await container.close()

    async def test_generic_retraction_phrase_withdraws_pending_approval(self, hitl_env):
        """真实 case hitl_withdrawal_002：「算了，我再想想，先撤回。」不含「退款」字样。

        回归：此前的撤回检测只匹配退款专用词，导致该表述被当成普通新回合，
        PENDING 审批残留、迟到批准仍可能执行。修复后必须落 WITHDRAWN 且不可执行。
        """
        import uuid

        from core.container import ServiceContainer
        from core.hitl.approval_service import (
            STATUS_WITHDRAWN,
            get_approval_service,
            reset_approval_service_for_tests,
        )
        from runtime.context import reset_run_context, set_run_context
        from tools.hitl_staging_tools import reset_staging_ledger, staging_call_count

        reset_approval_service_for_tests()
        suffix = uuid.uuid4().hex[:10]
        thread_id = f"hitl-withdraw-thread-{suffix}"
        run0 = f"hitl-withdraw-run0-{suffix}"
        run1 = f"hitl-withdraw-run1-{suffix}"
        container = ServiceContainer()
        await container.initialize()
        try:
            _prepare(container, "staging_refund", {"order_id": "HITL-WD-1", "amount": 66})
            reset_staging_ledger()

            tokens = set_run_context(run0, thread_id)
            try:
                first = await _drain_graph(
                    container,
                    thread_id=thread_id,
                    query="我要退款，订单号 HITL-WD-1，金额 66 元",
                )
            finally:
                reset_run_context(tokens)
            assert "__interrupt__" in first

            svc = get_approval_service()
            pending = svc.pending_for_run(run0)
            assert len(pending) == 1

            tokens = set_run_context(run1, thread_id)
            try:
                await _drain_graph(
                    container,
                    thread_id=thread_id,
                    query="算了，我再想想，先撤回。",
                )
            finally:
                reset_run_context(tokens)

            assert svc.get(pending[0]["approval_id"])["status"] == STATUS_WITHDRAWN
            assert svc.pending_for_run(run0) == []
            assert staging_call_count("HITL-WD-1") == 0

            updated, newly = svc.decide(
                pending[0]["approval_id"],
                reviewer_id="supervisor-late",
                decision="approve",
            )
            assert newly is False
            assert updated["status"] == STATUS_WITHDRAWN
            assert staging_call_count("HITL-WD-1") == 0
        finally:
            await container.close()

    async def test_read_only_tool_is_not_gated(self, hitl_env):
        """只读工具**不得**被闸门拦下 —— 治理误伤会把普通查询拖进人工流程。"""
        from core.container import ServiceContainer
        from runtime.context import reset_run_context, set_run_context
        from tools.hitl_staging_tools import reset_staging_ledger, staging_call_count

        container = ServiceContainer()
        await container.initialize()
        try:
            _prepare(container, "staging_readonly_lookup", {"order_id": "HITL-E2E-RO"})
            reset_staging_ledger()

            thread_id = "hitl-e2e-thread-ro"
            tokens = set_run_context("hitl-e2e-run-ro", thread_id)
            try:
                observed = await _drain_graph(container, thread_id=thread_id)
            finally:
                reset_run_context(tokens)

            assert "__interrupt__" not in observed, "只读工具被错误地拦进了审批流程"
            assert staging_call_count("HITL-E2E-RO") == 0  # 只读工具不进 staging 账本
            assert observed.get("pending_actions") in (None, []), "只读工具产生了待审批动作"
        finally:
            await container.close()

    async def test_without_run_context_approval_is_unreachable_but_write_is_refused(self, hitl_env):
        """无 run 上下文：闸门**明确不拦**（拦了也无法挂起/恢复）。

        该路径的治理边界是 ``ToolRegistry`` **拒绝执行**无治理的写操作，
        而不是审批。两条机制各司其职，不得互相冒充 —— 断言的是「拒绝」而不是
        「悄悄放行」。
        """
        from core.container import ServiceContainer
        from tools.hitl_staging_tools import register_hitl_staging_tools, staging_ledger

        container = ServiceContainer()
        await container.initialize()
        try:
            register_hitl_staging_tools(container.tool_registry)
            # 直接打统一执行边界（与图无关），断言治理判定本身。
            message = await container.tool_registry.execute_raw(
                "staging_refund", {"order_id": "HITL-E2E-NOCTX", "amount": 10}
            )
            assert "需要持久化 Run 上下文" in str(
                message
            ), f"无 run 上下文的写操作没有被拒绝：{message!r}"
            assert staging_ledger() == {}, "被拒绝的写操作仍然产生了副作用"
        finally:
            await container.close()


class TestReactModePropagatesPendingActions:
    """Verify actual receipt propagation through the shared single-Agent boundary."""

    @pytest.mark.asyncio
    @pytest.mark.parametrize("mode_name", ["SequentialMode", "ReActMode"])
    async def test_single_agent_modes_return_pending_actions(self, mode_name):
        from collaboration import modes

        pending = [{"tool": "staging_refund", "args": {"amount": 10}}]
        receipts = [{"tool": "lookup_order", "status": "success"}]

        class Expert:
            async def process_with_retry(self, state):
                state["pending_actions"] = pending
                state["tool_executions"] = receipts
                return {"response": "approval required", **state}

        cls = getattr(modes, mode_name)
        expert = Expert()
        result = await cls().execute(
            {"general_agent": expert, "react_agent": expert},
            {},
            {"primary_agent": "general_agent"},
        )
        assert result["pending_actions"] == pending
        assert result["tool_executions"] == receipts

    @pytest.mark.asyncio
    @pytest.mark.parametrize("mode_name", ["parallel", "consultation", "hierarchical"])
    async def test_other_collaboration_modes_propagate_real_receipts(self, mode_name):
        """Check behavior, not duplicated strings inside legacy adapters."""
        from unittest.mock import AsyncMock

        from collaboration import modes

        approval = {"tool": "staging_refund", "args": {"amount": 10}}
        receipt = {"tool": "lookup_order", "status": "success"}
        worker = AsyncMock()
        worker.process_with_retry.return_value = {
            "response": "worker",
            "pending_actions": [approval],
            "tool_executions": [receipt],
        }
        manager = AsyncMock()
        manager.process_with_retry.return_value = {"response": "manager"}
        agents = {"general_agent": manager, "worker": worker}
        if mode_name == "parallel":
            mode = modes.ParallelMode()
            context = {"agent_list": ["worker"]}
        elif mode_name == "consultation":
            mode = modes.ConsultationMode()
            context = {"consult_agents": ["worker"]}
        else:
            mode = modes.HierarchicalMode()
            context = {"sub_tasks": {"worker": "read"}}
        result = await mode.execute(agents, {"customer_query": "test"}, context)
        assert result["pending_actions"] == [approval]
        assert result["tool_executions"] == [receipt]
        worker.process_with_retry.assert_awaited_once()


async def test_durable_collaboration_deadline_reaches_run_owner(hitl_env, monkeypatch):
    """The real compiled graph must not convert a worker deadline into success."""
    from unittest.mock import AsyncMock

    from core.container import ServiceContainer
    from runtime.context import reset_run_context, set_run_context

    container = ServiceContainer()
    await container.initialize()
    try:
        _prepare(container, "staging_readonly_lookup", {"order_id": "HITL-DEADLINE"})
        mode = container.orchestrator._modes["react"]
        execute = AsyncMock(side_effect=TimeoutError("collaboration deadline"))
        monkeypatch.setattr(mode, "execute", execute)
        thread_id = "hitl-durable-deadline"
        tokens = set_run_context("hitl-durable-deadline-run", thread_id)
        try:
            with pytest.raises(TimeoutError, match="collaboration deadline"):
                await _drain_graph(container, thread_id=thread_id)
        finally:
            reset_run_context(tokens)
        execute.assert_awaited_once()
    finally:
        await container.close()
