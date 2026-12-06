"""高风险工具副作用的人工审批闸门（LangGraph interrupt / Command resume）。

设计意图
--------
本模块**不是** LangGraph ``interrupt`` API 的演示。目标是给「高风险 Tool
Side Effect」建立一条企业可用的治理边界：

    Agent 工具循环判定 HIGH 风险
      -> 不执行，写入 state["pending_actions"]
      -> 本节点创建 durable HumanApproval（PostgreSQL）
      -> interrupt(payload) 挂起；checkpoint 落库，run 转入 WAITING_APPROVAL
    人工 approve / edit / reject（RBAC API，reviewer != requester）
      -> 审批记录落终态
      -> worker 以 Command(resume=decision) 恢复本节点
      -> 按决策执行（执行仍经 runtime.side_effects 幂等 ledger）

两条独立的防线，缺一不可
------------------------
1. **审批**：防「不该做的被做了」——未获批准不执行。
2. **幂等 ledger**：防「做了一次被重做」——worker 崩溃 / at-least-once 重投递后，
   同一 ``run_id:approval:{approval_id}`` 在**本仓 ledger 层**只会被发起一次外部写。
   边界：外部系统端到端 exactly-once **NOT PROVIDED**（需下游接受同一把幂等键）。

已验证的 LangGraph 语义（langgraph 1.2.2 / Python 3.10，本仓库实测；1.2.2 为
``requirements-lock.txt`` 锁定且本地 venv 实际安装的版本）
--------------------------------------------------------------------
- **必须**显式设置 ``var_child_runnable_config``：该环境下 ``interrupt()``
  内部调用 ``get_config()`` 会抛
  ``RuntimeError: Called get_config outside of a runnable context``。
  不做 workaround 的节点 100% 无法收集到 interrupt。
- ``ainvoke(...)`` 在 interrupt 时**不抛异常**，而是在返回值里带
  ``__interrupt__``；同时 ``aget_state().next`` 非空（节点待重放）。
- **``ainvoke(None, config)`` 无法解除 interrupt**：实测它原样再次返回
  ``__interrupt__``、节点不推进。因此恢复必须显式传
  ``Command(resume=...)``；``runtime/bootstrap.py`` 里的
  ``invoke_graph_with_resume`` 的 ``ainvoke(None)`` 路径只适用于
  「崩溃恢复」而非「审批恢复」，两者必须区分。
- 恢复时节点从头重放：``interrupt()`` 之前的副作用会再跑一次。因此本节点
  在 interrupt 之前**只做无副作用的读操作**，创建审批走幂等 ``create_or_get``。
"""

from __future__ import annotations

import asyncio
import re
from typing import Any, cast

from core.logger import get_logger
from core.state import AgentState

logger = get_logger("core.hitl.gate")

#: 「收回退款请求」的表达。刻意**不**匹配泛化的「取消订单」——那是发起一笔新的
#: 改单动作，不是撤回已经挂起的审批。只有明确表达「不退了 / 取消退款」才触发撤回。
_REFUND_CANCELLATION_RE = re.compile(
    r"(不退了|先别退|别退了|不用退|不想退|取消退款|撤销退款|撤回退款|停止退款|不要退款|退款取消|退款不办了)"
)
#: 泛化的「收回/撤回」表达（如「算了，我再想想，先撤回。」）。
#:
#: 与退款专用词分开：仅在 ``withdraw_pending_on_cancellation`` 里使用，且该函数
#: 只撤回本会话仍 ``PENDING`` 的审批——没有待审批时是无害 no-op。这样既覆盖
#: 不带「退款」字样的撤回，又不会让「取消订单」被误当成撤回（后者不在词表内）。
#: 刻意**不**匹配裸「撤销」/「收回」：那些词会误命中「撤销订单」「收回刚才的话」
#: 等与已挂起审批无关的说法，进而撤回同线程里无关的 PENDING 审批。只保留明确的
#: 「撤回 / 撤销申请 / 取消申请」语义。
_WITHDRAWAL_INTENT_RE = re.compile(r"(撤回|撤销申请|取消申请)")
_ORDER_ID_RE = re.compile(r"\b(ORD[0-9A-Za-z_-]+)\b", re.IGNORECASE)

#: LangGraph 在 interrupt 发生时于返回值里注入的 key（实测 langgraph 1.2.2）。
INTERRUPT_KEY = "__interrupt__"


def _metrics() -> Any:
    try:
        from runtime import metrics as run_metrics

        return run_metrics
    except Exception:  # pragma: no cover
        return None


def has_durable_run_context() -> bool:
    """当前执行是否携带 durable AgentRun 上下文（所有风险处置共享的唯一实现）。

    解析失败一律返回 ``False``：**失败方向由各处置层显式决定**，而不是藏在这里。
    审批闸门拿到 ``False`` -> 不挂起（拦了也无法恢复）；无治理写操作检查拿到
    ``False`` -> 拒绝执行。把「未知」映射成「安全」永远发生在处置层，且必须是
    显式且向上的。
    """
    try:
        from runtime.context import get_current_run_id

        return bool(get_current_run_id())
    except Exception:
        return False


def declared_side_effect(tool_name: str, registry: Any, *, unknown: bool) -> bool:
    """注册表是否把 ``tool_name`` 声明为写操作（唯一查询实现）。

    查询逻辑只有一份；``unknown`` 策略由调用方显式传入，因为「无法判定」在
    *风险识别* 与 *写失败传播* 里的含义不同。任何用于**执行准入**的调用方都必须
    传 ``unknown=True``，绝不能把「查不到」当成「安全」放行副作用。
    """
    if registry is None or not hasattr(registry, "is_side_effect"):
        return unknown
    try:
        return bool(registry.is_side_effect(tool_name))
    except Exception:
        return unknown


def should_propose_approval(
    tool_name: str,
    arguments: dict[str, Any] | None,
    registry: Any = None,
) -> bool:
    """是否需要人工审批：**仅**分布式 run 路径 + ``HITL_ENABLED`` + HIGH 风险。

    三重收敛，缺一不拦：
      - ``HITL_ENABLED`` 总开关；
      - ``get_current_run_id()``：只有异步 Run 路径有 durable checkpoint 与
        run 上下文；``/api/chat`` 实时快路径无 run 上下文，拦了也无法挂起/恢复，
        因此明确不在此拦（该路径的治理边界由 ``is_ungoverned_side_effect``
        的 fail-closed 拒绝来覆盖，而不是假装也被审批保护）；
      - ``requires_approval(classify_risk(...))``：只有 HIGH。

    ``side_effect`` 必须**由调用方从注册表读出**并传下去：治理已开启时，
    「有副作用但没人认领风险等级」的工具要按 HIGH 处理（覆盖缺口的 fail-closed），
    而不是因为「忘了声明 risk_level」就判成 LOW 放行。注册表不可用时按最保守
    方向处理（``True`` = 视为有副作用）。
    """
    try:
        from core.config import HITL_ENABLED
    except Exception:
        return False
    if not HITL_ENABLED:
        return False

    if not has_durable_run_context():
        return False

    from .risk import classify_risk, requires_approval

    explicit = None
    if registry is not None and hasattr(registry, "risk_level_for"):
        explicit = registry.risk_level_for(tool_name)
    side_effect = declared_side_effect(tool_name, registry, unknown=True)
    return requires_approval(
        classify_risk(tool_name, explicit=explicit, arguments=arguments, side_effect=side_effect)
    )


def is_ungoverned_side_effect(
    tool_name: str,
    arguments: dict[str, Any] | None,
    registry: Any = None,
) -> bool:
    """该调用是否是「没有治理边界的写操作」——必须在执行前 fail closed。

    ``should_propose_approval`` 只回答「要不要把这笔写操作挂起等人工」；它在
    ``/api/chat`` 快路径上**故意**返回 ``False``（没有 durable run 上下文，
    interrupt 挂了也无法恢复）。但「不挂起」不等于「可以执行」：实时快路径
    没有 run 上下文，因而既没有审批、也没有 ``runtime.side_effects`` 幂等 ledger
    的保护。此函数把这个缺口显式化，供统一工具执行边界（``ToolRegistry``）
    在任何 transport（REST / SSE / WS / 多模态）调用写工具前判定。

    判定（strict fail-closed）：
      - 非副作用工具：不拦（只读查询照常执行）。
      - 有 durable run 上下文：不拦——异步 Run 路径由 ledger（+ 可选 HITL）
        治理，保持既有语义不变。
      - 无 run 上下文的**已声明副作用工具**：拒绝。没有 ledger 就没有幂等保护，
        没有 run 就无法走到审批，任何写操作都属于未治理边界。
    """
    if not declared_side_effect(tool_name, registry, unknown=True):
        return False
    return not has_durable_run_context()


def ungoverned_side_effect_message(tool_name: str) -> str:
    """被阻断调用的明确、可解释错误语义（供 ToolRegistry 直接返回）。"""
    return (
        f"错误：写操作工具 '{tool_name}' 需要持久化 Run 上下文（人工审批 + 幂等 ledger），"
        "实时快路径（无 run 上下文）拒绝执行。请改用异步 Run 接口 "
        "POST /api/runs。"
    )


def proposal_to_pending_action(
    action: str, arguments: dict[str, Any] | None, **extra: Any
) -> dict[str, Any]:
    """构造 ``state["pending_actions"]`` 条目。"""
    payload: dict[str, Any] = {"tool": action, "arguments": arguments or {}}
    payload.update(extra)
    return payload


def collect_pending_actions(state: dict[str, Any]) -> list[dict[str, Any]]:
    pending = list(state.get("pending_actions") or [])
    return [p for p in pending if isinstance(p, dict) and p.get("tool")]


def has_pending_interrupt(result: Any) -> bool:
    """执行结果是否表示「图正挂在 interrupt 上等人工」。

    LangGraph 在 interrupt 时不抛异常，而是在返回值注入 ``__interrupt__``。
    executor 用它决定「标记 WAITING_APPROVAL」而不是「标记 SUCCEEDED」。
    """
    if not isinstance(result, dict):
        return False
    return bool(result.get(INTERRUPT_KEY))


async def run_approval_gate(state: dict[str, Any], config: Any, container: Any) -> dict[str, Any]:
    """图节点：对 pending_actions 逐个 interrupt，恢复后按决策执行。"""
    pending = collect_pending_actions(state)
    if not pending:
        return {}

    from langgraph.types import interrupt

    from runtime.context import get_current_run_id

    from .approval_service import STATUS_APPROVED, TERMINAL_STATUSES, get_approval_service

    run_id = get_current_run_id() or ""
    thread_id = state.get("session_id") or ""
    service = get_approval_service()

    # langgraph 1.2.2 + Python 3.10：interrupt() 依赖的 get_config() 在深层
    # async 节点里拿不到 runnable config，必须显式注入（见模块 docstring 的实测）。
    from langchain_core.runnables.config import (
        RunnableConfig,
        var_child_runnable_config,
    )

    runnable_config: RunnableConfig = cast(RunnableConfig, config) if config else {}
    token = var_child_runnable_config.set(runnable_config)
    try:
        for action in pending:
            # 幂等：worker 重投递 / 节点重放都复用同一条审批，不重复打扰审批人。
            record = service.create_or_get(
                run_id=run_id,
                thread_id=thread_id,
                action=str(action.get("tool") or ""),
                risk_level=str(action.get("risk_level") or "high"),
                proposal=action.get("arguments") or {},
                user_id=state.get("user_id"),
                agent=action.get("agent"),
            )
            # Carry the immutable proposal identity into the execution result
            # so an evaluator can bind an executed side effect to *this*
            # approval (same run, tool and proposal), not any approval in the
            # run. It is a hash, not the raw proposal.
            action["_proposal_fingerprint"] = record.get("proposal_fingerprint")
            # APPROVED is terminal in the ledger but *resumable*: the executor
            # resumes it with Command(resume=decision). Only withdrawn,
            # rejected or expired records can never produce a decision.
            if (
                record.get("status") in TERMINAL_STATUSES
                and record.get("status") != STATUS_APPROVED
            ):
                # A retry can re-enter the gate after the approval was withdrawn
                # or expired. Interrupting on such a record would wait forever
                # for a decision that can never be made; treat it as a refusal
                # and let the normal rejected path finish the node.
                logger.warning(
                    "[HITL] 审批已处于终态，不再挂起 approval=%s status=%s",
                    record.get("approval_id"),
                    record.get("status"),
                )
                action["_approval_id"] = record.get("approval_id")
                action["_decision"] = {
                    "decision": "withdrawn" if record.get("status") == "WITHDRAWN" else "rejected"
                }
                continue
            decision = interrupt(
                {
                    "type": "human_approval_required",
                    "approval_id": record["approval_id"],
                    "run_id": run_id,
                    "thread_id": thread_id,
                    "action": record["action"],
                    "risk_level": record["risk_level"],
                    "proposal": record["proposal"],
                    "allowed_decisions": ["approve", "edit", "reject"],
                    "expires_at": record.get("expires_at"),
                }
            )
            action["_approval_id"] = record["approval_id"]
            action["_decision"] = decision or {}
    finally:
        var_child_runnable_config.reset(token)

    results = await execute_approved_actions(container, pending)
    return {"pending_actions": [], "approval_results": results}


async def execute_approved_actions(
    container: Any, pending: list[dict[str, Any]]
) -> list[dict[str, Any]]:
    """执行已批准的动作；拒绝/过期不执行；执行仍经 side-effect 幂等 ledger。

    ``tool_call_id`` 的选择是本函数的关键正确性点
    ---------------------------------------------
    ``ToolRegistry._idempotent_operation`` 要求同时具备 ``tool_call_id`` 与 run
    上下文才会走 ledger；缺 ``tool_call_id`` 会**静默降级为非幂等直调**。
    历史实现在这里调 ``execute_raw(name, args)`` 不传 ``tool_call_id``，于是
    「已批准的退款」在 worker 崩溃重投后会**再执行一次**——而 docstring 却声称
    「仍经 Tool idempotency」。这里改用审批 ID 派生确定性 call id：

        tool_call_id = "approval:{approval_id}"
        operation_key = f"{run_id}:approval:{approval_id}"

    它在同一次审批的任意次重试中恒定（审批幂等），因此 ledger 能正确去重；
    不同审批的 key 天然不同，不会误伤合法的第二次同类操作。
    """
    registry = getattr(container, "tool_registry", None)
    metrics = _metrics()
    results: list[dict[str, Any]] = []

    if registry is None:
        for action in pending:
            results.append(
                {"tool": action.get("tool"), "status": "error", "error": "ToolRegistryUnavailable"}
            )
        logger.error("[HITL] 容器内无 tool_registry，已批准动作无法执行")
        return results

    for action in pending:
        decision = action.get("_decision") or {}
        verdict = str(decision.get("decision", "")).strip().lower()
        tool_name = str(action.get("tool") or "")
        approval_id = str(action.get("_approval_id") or "")
        proposal_fingerprint = str(action.get("_proposal_fingerprint") or "")

        if verdict not in ("approve", "edit"):
            results.append(
                {
                    "tool": tool_name,
                    "approval_id": approval_id,
                    "proposal_fingerprint": proposal_fingerprint or None,
                    "status": "rejected",
                    "decision": verdict or "missing",
                    "reason": decision.get("reason", ""),
                }
            )
            if metrics is not None:
                metrics.record_approval_execution("rejected")
            logger.info(
                "[HITL] 不执行（决策=%s）tool=%s approval=%s", verdict, tool_name, approval_id
            )
            continue

        args = decision.get("edited_args") or action.get("arguments") or {}
        tool_call_id = f"approval:{approval_id}" if approval_id else ""

        if not registry.is_side_effect(tool_name):
            # 治理边界要求：被审批的高风险写操作必须声明 side_effect=True，
            # 否则 ledger 不会接管，等于失去崩溃重投的幂等保护。显式标注，
            # 不静默放行。
            logger.error(
                "[HITL] 高风险工具未声明 side_effect，缺少幂等保护 tool=%s approval=%s",
                tool_name,
                approval_id,
            )
            results.append(
                {
                    "tool": tool_name,
                    "approval_id": approval_id,
                    "proposal_fingerprint": proposal_fingerprint or None,
                    "status": "error",
                    "error": "ToolNotDeclaredSideEffect",
                }
            )
            if metrics is not None:
                metrics.record_approval_execution("error")
            continue

        try:
            # A refusal may be returned as an error payload without raising.
            # Do not mark it executed simply because execute_raw returned.
            from tools.tool_registry import ToolExecutionReceipt, ToolRegistry

            if isinstance(registry, ToolRegistry):
                receipt = await registry.execute_raw(
                    tool_name, args, tool_call_id=tool_call_id, return_receipt=True
                )
                if not isinstance(receipt, ToolExecutionReceipt) or not receipt.ok:
                    raise RuntimeError("approved side-effect was not confirmed as executed")
                result = receipt.value
            else:
                # Legacy injected registries retain the existing API contract.
                # Production uses ToolRegistry and requires a positive receipt.
                result = await registry.execute_raw(tool_name, args, tool_call_id=tool_call_id)
            results.append(
                {
                    "tool": tool_name,
                    "approval_id": approval_id,
                    "proposal_fingerprint": proposal_fingerprint or None,
                    "status": "executed",
                    "decision": verdict,
                    "result": result,
                }
            )
            if metrics is not None:
                metrics.record_approval_execution("executed")
            logger.info("[HITL] 已批准并执行 tool=%s approval=%s", tool_name, approval_id)
        except Exception as e:
            # execute_raw 对 side_effect 工具的失败会向上冒泡（否则写失败会被
            # 伪装成成功），因此这里必须记录真实失败并让上层决定 retry/DLQ。
            results.append(
                {
                    "tool": tool_name,
                    "approval_id": approval_id,
                    "proposal_fingerprint": proposal_fingerprint or None,
                    "status": "error",
                    "error": type(e).__name__,
                    "detail": str(e)[:500],
                }
            )
            if metrics is not None:
                metrics.record_approval_execution("error")
            logger.error(
                "[HITL] 批准后执行失败 tool=%s approval=%s err=%s",
                tool_name,
                approval_id,
                type(e).__name__,
            )
    return results


__all__ = [
    "INTERRUPT_KEY",
    "cancellation_order_id",
    "collect_pending_actions",
    "execute_approved_actions",
    "declared_side_effect",
    "has_durable_run_context",
    "has_pending_interrupt",
    "is_refund_cancellation",
    "is_withdrawal_intent",
    "is_ungoverned_side_effect",
    "proposal_to_pending_action",
    "run_approval_gate",
    "should_propose_approval",
    "ungoverned_side_effect_message",
    "withdraw_pending_on_cancellation",
]


def is_refund_cancellation(text: str) -> bool:
    """用户是否在明确收回一个退款/售后请求（而不是发起新的改单）。"""
    return bool(_REFUND_CANCELLATION_RE.search(text or ""))


def is_withdrawal_intent(text: str) -> bool:
    """用户是否在收回一个已挂起的请求（退款或更泛化的「撤回/撤销」）。

    只用于「有 PENDING 审批时才可能生效」的撤回路径；不会凭此发起新动作。
    """
    q = text or ""
    return bool(_REFUND_CANCELLATION_RE.search(q) or _WITHDRAWAL_INTENT_RE.search(q))


def cancellation_order_id(text: str) -> str | None:
    match = _ORDER_ID_RE.search(text or "")
    return match.group(1) if match else None


async def withdraw_pending_on_cancellation(
    state: AgentState | dict[str, Any],
) -> list[dict[str, Any]]:
    """新一轮用户消息若表示「不退了」，撤回本会话仍未决策的审批。

    为什么在**新回合入口**做，而不是在审批 API 做
    ------------------------------------------------
    - 审批 API 只处理「审批人对已有提案做决策」；撤回是发起人的动作。
    - 真正的审批恢复走 ``Command(resume=...)``，从 ``human_approval_gate`` 节点
      开始，不会经过 ``check_cache``；因此在这里撤回不会误伤合法恢复。
    - 若等到审批人点「批准」才发现用户已反悔，审批行早已是 APPROVED，业务动作
      会被执行——这正是必须消除的窗口。

    只撤回 ``PENDING``。已批准/已执行的动作保持原状：已经真实发生的退款不能被
    一句「不退了」伪装成未执行。
    """
    query = str(state.get("customer_query") or "")
    if not is_withdrawal_intent(query):
        return []
    thread_id = str(state.get("session_id") or "")
    if not thread_id:
        return []

    from .approval_service import get_approval_service

    service = get_approval_service()
    try:
        withdrawn = await asyncio.to_thread(
            service.withdraw_pending_for_thread,
            thread_id=thread_id,
            reason=query[:500],
            withdrawn_by=str(state.get("user_id") or "customer"),
            order_id=cancellation_order_id(query),
        )
    except Exception:
        # 撤回失败时**不能**让新回合静默继续并声称已取消：上层会看到空列表，
        # 但审批仍为 PENDING。显式记录，供监控与人工核对。
        logger.error("[HITL] 撤回待审批失败 thread=%s", thread_id, exc_info=True)
        raise

    if not withdrawn:
        return []

    # 关联的耐久 run 若仍停在 WAITING_APPROVAL，且已无其它待审批项，则收敛为
    # CANCELLED，避免它永久挂起。评测使用隔离 SQLite，run 不在库中时忽略。
    run_ids = {str(record.get("run_id") or "") for record in withdrawn} - {""}
    for run_id in run_ids:
        try:
            if service.pending_for_run(run_id):
                continue
            from runtime.run_service import get_run_service

            get_run_service().cancel_run(run_id)
        except Exception:  # noqa: BLE001 - absent/non-durable run is expected
            logger.debug("[HITL] run 不在耐久库中或已终态，跳过取消 run=%s", run_id)

    logger.info(
        "[HITL] 用户撤回退款请求 thread=%s approvals=%s",
        thread_id,
        [str(record.get("approval_id")) for record in withdrawn],
    )
    return withdrawn
