"""
Customer Service AI Agent 多智能体客服系统（v4.5 统一版）
LangGraph 状态机 + 双层路由 + 5种协作模式 + 二级缓存 + 通信总线 + RAG + 工具调用

v4.5 统一图构建：
- 消除 3 处图拓扑重复定义（multi_agent_customer_service / build_graph / container._build_graph）
- build_graph(container) 作为唯一图构建入口
- make_graph() 保留为向后兼容包装器（内部创建 ServiceContainer）
- 移除模块级全局变量，所有依赖通过容器注入

v4.3 运行时模式升级：
- sequential -> consultation -> parallel -> react 自动升级重试
- 质量评分极低时触发更复杂模式重新处理

v4.1 依赖注入：
- ServiceContainer（core/container.py）集中管理组件生命周期
"""

import asyncio
import contextlib
import re
import time

from langgraph.graph import StateGraph

from cache.cache_policy import graph_response_cache_allowed
from core.container import ServiceContainer
from core.logger import get_logger, set_trace_id
from core.state import AgentState
from core.streaming_context import get_stream_callback
from router.query_router import RoutingResult
from runtime.context import get_current_run_id
from tools.tool_registry import SideEffectExecutionError

logger = get_logger("graph")

#: Positive business facts that a failed ERP read could not have verified. A
#: response that asserts one of these after an ERP timeout/error is fabricated
#: evidence and must be replaced with an honest degraded answer. Refusal wording
#: ("暂时无法查询订单 ORD…") does not match these.
_UNVERIFIED_FACT_RE = re.compile(
    r"金额\s*[:：]?\s*\d|¥\s*\d|￥\s*\d|\d+\s*元|"
    r"(?:已发货|已签收|已完成|运输中|待发货|已退款|退款已到账)|"
    r"(?:SF|YT|ZTO|JD|EMS)\d{6,}|物流单号\s*[:：]\s*\S"
)

_ERP_DEGRADED_TEMPLATE = (
    "抱歉，订单/库存系统当前无法查询，暂时无法确认订单状态、金额、物流或退款资格。"
    "为避免提供不准确信息，请稍后重试；如急需处理，可转人工客服核实。"
)


def _asserts_unverified_erp_facts(response: str) -> bool:
    """True when a response states concrete ERP facts that were not verifiable."""
    return bool(response and _UNVERIFIED_FACT_RE.search(response))


#: Timeout raised by ``asyncio.wait_for`` on Python 3.10 is **not** the builtin
#: ``TimeoutError`` (they were unified only in 3.11). Checking only the builtin
#: silently swallowed durable-mode SLA deadlines into the generic
#: "处理出错，请重试" fallback, so a run that should have been retried/DLQ'd was
#: recorded as a normal (but failed) answer. Match both on every interpreter.
_TIMEOUT_ERRORS: tuple[type[BaseException], ...] = (TimeoutError, asyncio.TimeoutError)


def _format_duration(seconds: float) -> str:
    """格式化耗时显示"""
    if seconds < 1:
        return f"{seconds * 1000:.0f}ms"
    return f"{seconds:.1f}s"


async def _emit_status(state: AgentState | dict, phase: str, message: str) -> None:
    """图节点状态 emit 辅助函数（v6.0: 全链路 SSE 流式）

    从 state 中获取 stream_callback，发出 status 事件。
    回调不存在或抛出异常时不传播，仅 debug log。
    """
    cb = get_stream_callback(state)
    if cb:
        try:
            await cb({"type": "status", "phase": phase, "content": message})
        except Exception:
            logger.debug(f"_emit_status: callback failed (phase={phase})", exc_info=True)


# ===== v4.5: 唯一图构建入口 =====


def build_graph(container: ServiceContainer, checkpointer=None):
    """通过 ServiceContainer 构建 LangGraph 工作流图（唯一图构建入口）

    三层状态机架构：
      Layer 0: Cache Check（check_cache）— 缓存命中直接跳到 final_response
      Layer 1: Router（classify_query_node）— 双层意图识别 + 复杂度评分
      Layer 2: Expert Agent（5 种协作模式节点）— 动态路由选择（含 ReAct 推理）
      Layer 3: ResponseAgent（final_response_node）— 缓存/会话/SLA/事件

    v4.3: 运行时模式升级（sequential -> consultation -> parallel -> react）
    v5.2: 支持 checkpointer 参数，实现对话状态持久化和断点续传

    Args:
        container: ServiceContainer 依赖注入容器
        checkpointer: LangGraph Checkpointer（生产 AsyncPostgresSaver /
            开发 MemorySaver），None 则不启用持久化

    Usage:
        container = ServiceContainer()
        await container.initialize()
        app = build_graph(container, checkpointer=container.checkpointer)
        # thread_id == session_id 实现对话续传
        config = {"configurable": {"thread_id": session_id}}
        result = await app.ainvoke(state, config=config)
    """
    c = container  # 短别名，闭包捕获

    # ---- 容器绑定的图节点 ----

    async def _classify_query_node(state: AgentState) -> AgentState:
        """双层路由节点：LLM Router + Rule Classifier + 复杂度评分（v3.2: 熔断器降级）
        v4.1: 从 state 传播 trace_id 到 contextvars
        Knowledge retrieval is owned by the selected domain agent.
        """
        trace_id = state.get("trace_id", "")
        if trace_id:
            set_trace_id(trace_id)

        await _emit_status(state, "classify", "📋 正在分类问题...")

        query = state["customer_query"]
        session_id = state.get("session_id", "default")

        # v6.3: 并行化独立的初始化操作 — session 创建、router 初始化、上下文获取
        # session 创建 + router 初始化 互相独立，先并行执行
        init_tasks = [c.session_mgr.create_session(session_id)]
        if c.router is None:
            init_tasks.append(c._init_router())
        await asyncio.gather(*init_tasks)
        if state.get("user_id"):
            c.session_mgr.set_user_id(session_id, str(state["user_id"]))

        context = await c.session_mgr.get_conversation_context(session_id)
        context_text = "\n".join([m.get("content", "") for m in context[-6:]]) if context else ""

        # v3.2: 熔断器检查 — OPEN 状态时跳过 LLM，仅用规则分类
        if not await c.circuit_breaker.should_allow():
            logger.warning("[Router] LLM 熔断中，降级为纯规则分类")
            from router.query_router import INTENT_AGENT_MAP

            rule_type, _, complexity = c.router._rule_classify_and_score(
                query,
                context_text,
            )
            final_type = rule_type or "general_inquiry"
            result = RoutingResult(
                query_type=final_type,
                agent_name=INTENT_AGENT_MAP.get(final_type, "general_agent"),
                complexity=complexity,
                fast_path=complexity < c.router.complexity_threshold,
                confidence=0.3,
                raw_llm_result="[circuit_breaker_open]",
                rule_override=True,
            )
        else:
            try:
                result = await c.router.route(
                    query,
                    context_text,
                    user_id=state.get("user_id"),
                )
            except Exception as e:
                logger.warning(f"[Router] 路由异常，降级到通用查询: {e}")
                result = RoutingResult(
                    query_type="general_inquiry",
                    agent_name="general_agent",
                    complexity=30,
                    fast_path=True,
                    confidence=0.0,
                    raw_llm_result="[error_fallback]",
                    rule_override=True,
                )

        # Only the sanitized category is persisted, never raw model text.
        raw_route = result.raw_llm_result
        if raw_route == "rule_shortcut":
            state["route_source"] = "rule_shortcut"
        elif raw_route == "[circuit_breaker_open]":
            state["route_source"] = "circuit_breaker_open"
        elif raw_route in ("[error_fallback]", "llm_error", "no_llm"):
            state["route_source"] = "error_fallback"
        elif raw_route:
            state["route_source"] = "llm_arbitrated"
        else:
            state["route_source"] = "unavailable"
        state["query_type"] = result.query_type
        state["current_agent"] = result.agent_name
        state["complexity"] = result.complexity
        state["fast_path"] = result.fast_path
        state["collaboration_mode"] = ""

        logger.info(
            f"[Router] type={result.query_type} agent={result.agent_name} "
            f"complexity={result.complexity} fast_path={result.fast_path}"
        )

        # v6.3: 黑板写入 fire-and-forget（不阻塞主流程）
        asyncio.create_task(
            c.bb.write(
                "last_routing",
                {
                    "query_type": result.query_type,
                    "agent": result.agent_name,
                    "complexity": result.complexity,
                },
            )
        )

        await _emit_status(
            state, "classify", f"📋 分类结果: {result.query_type} (agent={result.agent_name})"
        )

        return state

    async def _check_cache_node(state: AgentState) -> AgentState:
        """缓存检查节点（v6.0: SSE 状态流式 + 缓存伪流式）"""
        query = state["customer_query"]

        # 新回合入口：用户若明确说「不退了」，先撤回本会话仍未决策的审批。
        # 合法审批恢复从 human_approval_gate 重放，不经过本节点，因此不会误撤回。
        from core.hitl.gate import withdraw_pending_on_cancellation

        withdrawn = await withdraw_pending_on_cancellation(state)
        if withdrawn:
            state["withdrawn_approvals"] = [
                {
                    "approval_id": record.get("approval_id"),
                    "run_id": record.get("run_id"),
                    "action": record.get("action"),
                    "status": record.get("status"),
                }
                for record in withdrawn
            ]

        # A new turn must not inherit evidence or approval proposals from the
        # previous checkpointed turn. An interrupt resume restarts at the gate,
        # not at this entry node, so pending approvals remain durable on resume.
        state["episode_completed_run_id"] = None
        state["route_source"] = "unavailable"
        state["tool_executions"] = []
        state["erp_read_status"] = ""
        state["degraded_reason"] = ""
        state["pending_actions"] = []
        state["approval_results"] = []
        state["_quality_gate_checked"] = False
        state["_needs_upgrade"] = False
        state["_retried"] = False
        state["_upgrade_attempts"] = 0
        state["_upgrade_target"] = ""
        state["_upgrade_context"] = {}
        state["handoff_ticket_id"] = ""
        state["handoff_status"] = ""

        # A live human takeover suspends automatic replies for this session.
        # Check before cached answer delivery as well as before the router.
        from core import config as cfg

        if cfg.HUMAN_HANDOFF_ENABLED and state.get("user_id") and state.get("session_id"):
            from core.handoff_service import get_handoff_service

            try:
                ticket = await asyncio.to_thread(
                    get_handoff_service().active_for_session,
                    session_id=state["session_id"],
                    customer_id=state["user_id"],
                )
            except Exception:
                # With the human channel enabled, do not silently fall back to
                # the autonomous bot while the handoff DB is unavailable.
                logger.error("[Handoff] active ticket lookup unavailable", exc_info=True)
                state["response"] = "人工客服通道暂不可用，请稍后重试。"
                state["cached"] = True
                state["collaboration_mode"] = "handoff_unavailable"
                state["degraded_reason"] = "handoff_lookup_unavailable"
                return state
            if ticket:
                state["handoff_ticket_id"] = ticket["ticket_id"]
                state["handoff_status"] = ticket["status"]
                state["response"] = "会话已转人工客服，请通过人工工单继续沟通。"
                state["cached"] = True
                state["current_agent"] = "human_handoff"
                state["collaboration_mode"] = "human_handoff"
                return state

        await _emit_status(state, "cache", "🔍 检查缓存中...")

        if c.cache is not None and graph_response_cache_allowed(
            state, durable_run=bool(get_current_run_id())
        ):
            # P0-02: 读取端携带可信 user_id，缓存按 read_scope_keys 探测
            # SHARED + 调用方作用域。读取发生在路由分类前，intent 未知，故不传 intent_type。
            cache_metadata = {
                "user_id": state.get("user_id"),
            }
            cached = c.cache.get(query, metadata=cache_metadata)
        else:
            cached = None
        if cached:
            await _emit_status(state, "cache", "⚡ 缓存命中，快速响应中...")

            # v6.0: 缓存伪流式 — 分块输出缓存内容
            stream_callback = get_stream_callback(state)
            if stream_callback:
                chunk_size = 20
                interval = 0.03
                for i in range(0, len(cached), chunk_size):
                    try:
                        await stream_callback(
                            {"type": "chunk", "content": cached[i : i + chunk_size]}
                        )
                    except Exception:
                        logger.debug("cache pseudo-stream callback failed")
                    await asyncio.sleep(interval)

            state["response"] = cached
            state["cached"] = True
            state["current_agent"] = "cache"
            state["collaboration_mode"] = "cache_hit"
            logger.info(f"[Cache] HIT: {query[:30]}...")
        else:
            await _emit_status(state, "cache", "🔍 L1 未命中，进行语义匹配...")
            state["cached"] = False
            logger.debug(f"[Cache] MISS: {query[:30]}...")
        return state

    async def _execute_collaboration(
        state: AgentState,
        mode_name: str,
    ) -> AgentState:
        """统一执行协作模式"""
        # 确保 agents 已初始化
        if not c.agents_dict:
            await c._init_agents()

        start = time.time()
        try:
            routing_result = RoutingResult(
                query_type=state.get("query_type", "general_inquiry"),
                agent_name=state.get("current_agent", "general_agent"),
                complexity=state.get("complexity", 0),
                fast_path=state.get("fast_path", True),
            )
            _, ctx = c.orchestrator.build_context(routing_result, state)
            mode = c.orchestrator._modes.get(mode_name)
            if not mode:
                mode = c.orchestrator._modes["sequential"]
                mode_name = "sequential"

            # v6.0: emit agent_switch 和 mode 事件
            agent_name = routing_result.agent_name
            await _emit_status(state, "route", f"🔄 协作模式: {mode_name}, Agent: {agent_name}")
            cb = get_stream_callback(state)
            if cb:
                with contextlib.suppress(Exception):
                    await cb({"type": "agent_switch", "from": "router", "to": agent_name})

            result = await mode.execute(c.agents_dict, dict(state), ctx)
        except Exception as e:
            logger.error(f"[{mode_name}] error: {e}", exc_info=True)
            if isinstance(e, SideEffectExecutionError) or (
                isinstance(e, _TIMEOUT_ERRORS) and get_current_run_id()
            ):
                # Durable mode deadlines and failed writes belong to AgentRun,
                # not a successful customer-response fallback. The ledger guards
                # replay of external writes; local timeout is not proof of nonexecution.
                raise
            result = {
                "response": "处理出错，请重试",
                "mode": mode_name,
                "agents_used": [],
            }

        elapsed = time.time() - start
        state["response"] = result.get("response", "")
        state["collaboration_mode"] = result.get("mode", mode_name)
        state["agents_used"] = result.get("agents_used", [])
        # Collaboration modes execute on dict(state) copies. Propagate their
        # real tool execution receipts to the graph before outcome evaluation.
        # Replace (do not append): checkpoint state may contain a prior turn.
        state["tool_executions"] = list(result.get("tool_executions") or [])
        if result.get("erp_read_status"):
            state["erp_read_status"] = str(result["erp_read_status"])
        if result.get("degraded_reason"):
            state["degraded_reason"] = str(result["degraded_reason"])
        # human-in-the-loop：Agent 工具循环把 HIGH 风险副作用**摘出**到
        # pending_actions（此处并未执行）。必须透传给下游 human_approval_gate
        # 节点，否则被摘出的动作会被静默丢弃 —— 那等于「高风险写操作既没执行
        # 也没审批」，是最危险的失败模式。
        pending = result.get("pending_actions") or []
        state["pending_actions"] = list(pending)
        # Guard must run *before* the approval gate: ``interrupt()`` does not
        # commit the gate node's mutations, so a fake approval id or false
        # completion claim written by the agent would otherwise survive the
        # interrupt path and reach the customer.
        if state.get("response"):
            try:
                from agents.response_agent import _guard_unverified_business_claims

                state["response"] = _guard_unverified_business_claims(
                    state, str(state["response"])
                )
            except Exception:
                logger.warning("[%s] 响应声明守卫失败", mode_name, exc_info=True)
        if pending:
            logger.info("[%s] %d 个高风险动作待人工审批", mode_name, len(state["pending_actions"]))
        logger.info(f"[{mode_name}] agents={state['agents_used']} {_format_duration(elapsed)}")
        return state

    def _make_collaboration_node(mode_name: str):
        """协作模式节点工厂"""

        async def _node(state: AgentState) -> AgentState:
            return await _execute_collaboration(state, mode_name)

        _node.__doc__ = f"{mode_name} 协作模式节点"
        _node.__name__ = f"{mode_name}_node"
        return _node

    async def _human_approval_gate_node(state: AgentState, config) -> AgentState:
        """human-in-the-loop 审批闸门节点（见 ``core/hitl/gate.py``）。

        无 ``pending_actions`` 时直接返回 —— 这是绝大多数请求的路径，因此这里是
        纯 no-op，**不得**为普通问答引入任何审批开销或 interrupt 行为。
        """
        from core.hitl.gate import collect_pending_actions, run_approval_gate

        # The gate interrupts *before* final_response, so ResponseAgent's
        # post-processing never runs on this path. Sanitize unverified business
        # claims here as well: an attacker-supplied approval id or a false
        # "refund completed" sentence must not survive just because the safe
        # action is parked for human approval.
        if state.get("response") and collect_pending_actions(state):
            try:
                from agents.response_agent import _guard_unverified_business_claims

                state["response"] = _guard_unverified_business_claims(
                    state, str(state["response"])
                )
            except Exception:
                logger.warning("[HITL] 响应声明守卫失败", exc_info=True)

        result = await run_approval_gate(dict(state), config, c)
        if not result:
            return state
        state.update(result)
        return state

    async def _quality_gate_node(state: AgentState) -> AgentState:
        """Score a candidate before cache/events and allow at most one safe retry.

        No response side effects are emitted here. Never replay a tool-backed,
        pending-approval or approved action simply because a heuristic score is
        low. This intentionally prioritizes write safety over recovery rate.
        """
        from core import config as cfg

        state["_quality_gate_checked"] = True
        state["_needs_upgrade"] = False
        if not (cfg.EVAL_RETRY_ENABLED and cfg.MODE_UPGRADE_ENABLED):
            return state
        if state.get("cached") or state.get("collaboration_mode") != "sequential":
            return state
        if state.get("_upgrade_attempts", 0) >= 1:
            return state
        if (
            state.get("pending_actions")
            or state.get("approval_results")
            or state.get("tool_executions")
        ):
            logger.info("[ModeUpgrade] Skip retry: tool activity or human action exists")
            return state
        if not c.response_agent or not c.orchestrator:
            return state

        evaluated = c.response_agent._evaluate_quality(dict(state))
        if not evaluated or evaluated.get("score", 100) >= cfg.EVAL_RETRY_THRESHOLD:
            return state
        target, upgrade_context = c.orchestrator.upgrade_mode("sequential", state)
        if target == "sequential" or target not in c.orchestrator._modes:
            return state
        state["_needs_upgrade"] = True
        state["_upgrade_target"] = target
        state["_upgrade_context"] = dict(upgrade_context)
        logger.info("[ModeUpgrade] pre-finalization retry sequential -> %s", target)
        return state

    async def _mode_upgrade_retry_node(state: AgentState) -> AgentState:
        """Execute one upgraded collaboration, then revisit the HITL gate."""
        mode_name = state.get("_upgrade_target", "")
        mode = c.orchestrator._modes.get(mode_name)
        state["_upgrade_attempts"] = int(state.get("_upgrade_attempts", 0)) + 1
        state["_needs_upgrade"] = False
        state["_retried"] = True
        if not mode:
            logger.warning("[ModeUpgrade] no mode found: %s", mode_name)
            return state

        result = await mode.execute(
            c.agents_dict,
            dict(state),
            dict(state.get("_upgrade_context") or {}),
        )
        # Receipts and approval proposals do not depend on model prose.
        # An empty response must not drop actions before the second HITL gate.
        state["collaboration_mode"] = result.get("mode", mode_name)
        state["agents_used"] = list(result.get("agents_used") or [])
        state["tool_executions"] = list(result.get("tool_executions") or [])
        state["pending_actions"] = list(result.get("pending_actions") or [])
        if result.get("erp_read_status"):
            state["erp_read_status"] = str(result["erp_read_status"])
        if result.get("degraded_reason"):
            state["degraded_reason"] = str(result["degraded_reason"])
        if result.get("response"):
            state["response"] = result["response"]
        else:
            state["response"] = "暂未生成完整答复，请稍后重试。"
            state["degraded_reason"] = state.get("degraded_reason") or "mode_upgrade_empty_response"
        return state

    def _select_quality_path(state: AgentState) -> str:
        return "mode_upgrade_retry" if state.get("_needs_upgrade") else "final_response"

    async def _final_response_node(state: AgentState) -> AgentState:
        """Finalize once, after quality retry and the approval gate are finished."""
        episode_owner = state.get("episode_run_id")
        if not c.agents_dict:
            await c._init_agents()

        from core import config as cfg

        if cfg.HUMAN_HANDOFF_ENABLED and not state.get("cached"):
            from core.outcome import classify_outcome

            # Refund/ERP approval (HITL) is not customer support takeover.
            # Only an explicit customer request or an explicit support-transfer
            # answer can create a human service ticket. Do not interpret a
            # rejected/pending write approval as an automatic support transfer.
            query_text = str(state.get("customer_query") or "")
            response_text = str(state.get("response") or "")
            customer_asked_human = any(
                phrase in query_text
                for phrase in ("转人工", "人工客服", "真人客服", "人工坐席", "人工接管")
            )
            assistant_requested_human = any(
                phrase in response_text
                for phrase in ("请转人工客服", "为您转接人工", "建议联系人工客服", "转接人工客服")
            )
            if (
                not state.get("pending_actions")
                and not state.get("approval_results")
                and (
                    customer_asked_human
                    or (assistant_requested_human and classify_outcome(state).requires_human_action)
                )
            ):
                if state.get("user_id") and state.get("session_id"):
                    from core.handoff_service import get_handoff_service

                    try:
                        ticket = await asyncio.to_thread(
                            get_handoff_service().create_or_get,
                            session_id=state["session_id"],
                            customer_id=state["user_id"],
                            reason=state.get("customer_query", "")[:2000],
                            source="agent",
                            initial_message=state.get("customer_query", "")[:4096],
                        )
                    except Exception:
                        logger.error("[Handoff] unable to persist ticket", exc_info=True)
                        state["response"] = "暂未成功创建人工客服工单，请稍后重试。"
                        state["handoff_status"] = "UNAVAILABLE"
                        state["degraded_reason"] = "handoff_ticket_create_failed"
                    else:
                        state["handoff_ticket_id"] = ticket["ticket_id"]
                        state["handoff_status"] = ticket["status"]
                        state["response"] = (
                            "已创建人工客服工单，请通过该工单继续沟通。"
                            f" 工单编号：{ticket['ticket_id']}"
                        )
                else:
                    state["response"] = "无法确认会话用户身份，尚未创建人工工单。请登录后重试。"
                    state["handoff_status"] = "IDENTITY_REQUIRED"
                    state["degraded_reason"] = "handoff_identity_unverified"

        elif not state.get("handoff_ticket_id"):
            # The human channel is disabled for this deployment. A model reply
            # must never claim a transfer that did not happen: only a persisted
            # ticket authorizes "已转人工". Replace a false claim with the truth.
            response_text = str(state.get("response") or "")
            if any(
                phrase in response_text
                for phrase in ("已转人工", "已转接人工", "已为您转接", "人工接管成功")
            ):
                state["response"] = (
                    "当前人工客服通道未开启，暂时无法转接人工；请稍后重试或通过其他渠道联系客服。"
                )
                state["handoff_status"] = "UNAVAILABLE"
                state["degraded_reason"] = (
                    state.get("degraded_reason") or "handoff_channel_disabled"
                )

        # ERP timeout/error must never become confirmed business facts. If the
        # prose asserts an amount/status/tracking that a failed read could not
        # have verified, replace it with an honest degraded answer.
        erp_read_status = str(state.get("erp_read_status") or "")
        if erp_read_status in {"timeout", "error"} and _asserts_unverified_erp_facts(
            str(state.get("response") or "")
        ):
            state["response"] = _ERP_DEGRADED_TEMPLATE
            state["degraded_reason"] = state.get("degraded_reason") or f"erp_read_{erp_read_status}"

        if c.response_agent:
            try:
                state = await c.response_agent.process(dict(state))
            except Exception as e:
                logger.error(f"[ResponseAgent] error: {e}, 降级到基础处理", exc_info=True)
                _fallback_post_process(state)
        else:
            logger.warning("[ResponseAgent] 未初始化，使用基础后处理")
            _fallback_post_process(state)

        # The marker is persisted by LangGraph together with this terminal node
        # output, after post-processing. It is not a model-generated flag.
        from runtime.context import get_current_run_id

        active_run = get_current_run_id()
        state["episode_run_id"] = episode_owner
        state["episode_completed_run_id"] = (
            active_run if active_run and active_run == episode_owner else None
        )
        return state

    def _fallback_post_process(state: AgentState):
        """Do not cache an answer that bypassed the normal finalization checks."""
        state["degraded_reason"] = (
            state.get("degraded_reason") or "response_postprocess_unavailable"
        )

    def _select_collaboration_mode(state: AgentState) -> str:
        """LangGraph Conditional Edge：委托 orchestrator 统一选择"""
        routing_result = RoutingResult(
            query_type=state.get("query_type", "general_inquiry"),
            agent_name=state.get("current_agent", "general_agent"),
            complexity=state.get("complexity", 0),
            fast_path=state.get("fast_path", True),
        )
        mode_name = c.orchestrator.select_mode_name(routing_result, state)
        logger.info(f"[ModeSelect] -> {mode_name}")
        return mode_name

    # ---- 构建图 ----
    workflow = StateGraph(AgentState)

    # 添加节点
    workflow.add_node("classify_query", _classify_query_node)
    workflow.add_node("check_cache", _check_cache_node)
    workflow.add_node("sequential", _make_collaboration_node("sequential"))
    workflow.add_node("parallel", _make_collaboration_node("parallel"))
    workflow.add_node("consultation", _make_collaboration_node("consultation"))
    workflow.add_node("hierarchical", _make_collaboration_node("hierarchical"))
    workflow.add_node("react", _make_collaboration_node("react"))
    # human-in-the-loop 审批闸门：必须位于「协作模式」与「final_response」之间。
    # 放这里的原因：工具副作用由 Agent 工具循环发起（协作节点内），闸门在其之后
    # 统一拦截；而 final_response 之前完成审批，才能让最终回复反映真实执行结果
    # （被拒绝时不能让 Agent 宣称「已退款」）。
    workflow.add_node("human_approval_gate", _human_approval_gate_node)
    workflow.add_node("quality_gate", _quality_gate_node)
    workflow.add_node("mode_upgrade_retry", _mode_upgrade_retry_node)
    workflow.add_node("final_response", _final_response_node)

    # 入口：缓存检查（命中直接跳到 final_response，跳过 LLM 路由）
    workflow.set_entry_point("check_cache")

    # cache -> 条件分支：命中直接返回，未命中进入路由
    workflow.add_conditional_edges(
        "check_cache",
        lambda s: "final_response" if s.get("cached", False) else "classify_query",
        {
            "final_response": "final_response",
            "classify_query": "classify_query",
        },
    )

    # classify -> 条件路由选择协作模式（含 react 模式）
    workflow.add_conditional_edges(
        "classify_query",
        _select_collaboration_mode,
        {
            "sequential": "sequential",
            "parallel": "parallel",
            "consultation": "consultation",
            "hierarchical": "hierarchical",
            "react": "react",
        },
    )

    # 所有协作模式 -> human_approval_gate -> final_response
    workflow.add_edge("sequential", "human_approval_gate")
    workflow.add_edge("parallel", "human_approval_gate")
    workflow.add_edge("consultation", "human_approval_gate")
    workflow.add_edge("hierarchical", "human_approval_gate")
    workflow.add_edge("react", "human_approval_gate")
    workflow.add_edge("human_approval_gate", "quality_gate")
    workflow.add_conditional_edges(
        "quality_gate",
        _select_quality_path,
        {
            "mode_upgrade_retry": "mode_upgrade_retry",
            "final_response": "final_response",
        },
    )
    workflow.add_edge("mode_upgrade_retry", "human_approval_gate")

    # 结束
    workflow.set_finish_point("final_response")

    # v5.2: 支持 checkpointer 实现对话状态持久化
    compile_kwargs = {}
    if checkpointer is not None:
        compile_kwargs["checkpointer"] = checkpointer
    app = workflow.compile(**compile_kwargs)
    logger.info(
        "[Graph] LangGraph v4.5 构建完成 - 缓存前置 + 5种协作模式 + RAG + 审批前置的单次质量升级"
    )
    return app


# ===== 向后兼容：make_graph() 包装器 =====


_default_container = None


def make_graph():
    """向后兼容包装器：内部使用单例 ServiceContainer 并调用其 _build_graph()。

    注意：此函数会使用一个单例的 ServiceContainer 实例，
    仅包含同步初始化的基础设施组件（不包含 LLM/Agents/Router 等异步组件）。
    图节点会在首次调用时懒初始化所需组件。

    checkpointer 由容器生命周期决定：生产需 postgres 后端，开发/测试回退
    MemorySaver（由 ``_build_graph`` 保证，生产缺失会 fail closed）。
    此入口服务于 ``langgraph.json`` 本地开发图，不用于生产编排。
    """
    global _default_container
    if _default_container is None:
        _default_container = ServiceContainer()
    _default_container._build_graph()
    return _default_container.graph_app


if __name__ == "__main__":
    app = make_graph()
    logger.info("Customer Service AI Agent 多智能体客服系统 v4.5 启动成功")
