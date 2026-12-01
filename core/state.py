"""AgentState - 单一定义点（v4.4: 消除多处重复定义；v5.1: 多模态扩展）"""

from typing import Any, TypedDict


class AgentState(TypedDict, total=False):
    session_id: str
    # Durable checkpoint owner; server-issued AgentRun ID, never user history.
    episode_run_id: str | None
    # Written only at the final graph node, bound to the server-owned run.
    episode_completed_run_id: str | None
    current_agent: str
    customer_query: str
    query_type: str
    route_source: str  # sanitized current-turn routing provenance
    response: str
    complexity: int
    fast_path: bool
    collaboration_mode: str
    cached: bool
    agents_used: list[str]
    resolution_status: str  # resolved | uncertain | failed | escalated
    # v6.4: 业务结果契约（core.outcome.Outcome）——区分"交付"与"解决"。
    # degraded 为真表示 LLM/工具/检索发生降级，交付的可能是兜底文案。
    degraded: bool
    erp_read_status: str  # ok | timeout | error; direct ERP read only
    degraded_reason: str
    # 检索通道降级（向量/BM25/rerank 任一不可用）。必须在此声明，否则按
    # LangGraph 语义不会跨节点传播；由协作模式透传到图状态，供 core.outcome
    # 区分「回答已交付」与「检索证据可靠」。
    retrieval_degraded: bool
    outcome: object  # core.outcome.Outcome（避免 core.state -> core.outcome 循环）
    # 真实执行过的工具调用（{"tool": str, "ok": bool}）。由
    # ``agents/base_agent.py::_record_tool_execution`` 在工具真的返回后追加；
    # 被 HITL 摘出、从未执行的调用**不会**出现（它们只在 pending_actions）。
    # 它是 core.outcome 判定"业务解决有独立证据"的唯一执行侧信号。
    tool_executions: list[dict]
    trace_id: str
    stream_callback: object  # v4.2: SSE 流式回调
    # v5.1: 多模态扩展
    multimodal_content: (
        list  # OpenAI 多模态消息内容列表 [{"type":"text",...}, {"type":"image_url",...}]
    )
    has_multimodal: bool  # 是否包含多模态内容（用于快速判断）
    # P0-04: 认证用户身份 — 由 _run_graph 在可信请求边界写入，供下游
    # Cache / Quota / Tool AuthZ / Audit 消费。所有 transport 必须一致传递。
    user_id: str | None
    # human-in-the-loop 审批闸门（未发布版本；runtime 版本仍为 6.3）。
    # ``pending_actions``：被判定为 HIGH 风险、已从工具循环**摘出**（尚未执行）
    # 的副作用动作，交由 ``human_approval_gate`` 节点逐个 interrupt 等人工决策。
    # ``approval_results``：闸门恢复后每条动作的执行/拒绝结果。
    pending_actions: list[dict]
    approval_results: list[dict]
    # 本回合因用户撤回而失效的既有审批（审计用；不含参数正文）。
    withdrawn_approvals: list[dict]
    handoff_ticket_id: str
    handoff_status: str
    # Quality upgrade runs at most once, before final response side effects.
    _quality_gate_checked: bool
    _upgrade_attempts: int
    _needs_upgrade: bool
    _upgrade_target: str
    _upgrade_context: dict
    _retried: bool


def build_initial_state(
    *,
    session_id: str,
    customer_query: str,
    user_id: str | None = None,
    multimodal_content: list | None = None,
    episode_run_id: str | None = None,
    trace_id: str = "",
) -> dict[str, Any]:
    """构造一轮新请求的初始图状态（快路径与耐久路径共用的唯一契约）。

    ``api/app.py`` 实时快路径与 ``runtime/bootstrap.py`` 异步 Worker 必须从同
    一个工厂取初始状态；两侧各写一份字面量会在新增字段时静默漂移。
    ``episode_run_id`` 由调用方传入：快路径无 run 上下文传 ``None``，Worker 传
    ``get_current_run_id()``。
    """
    state: dict[str, Any] = {
        "session_id": session_id,
        "episode_run_id": episode_run_id,
        "episode_completed_run_id": None,
        "user_id": user_id,
        "current_agent": "",
        "customer_query": customer_query,
        "query_type": "",
        "response": "",
        "complexity": 0,
        "fast_path": True,
        "collaboration_mode": "",
        "cached": False,
        "agents_used": [],
        "resolution_status": "",
        "trace_id": trace_id,
        "retrieval_degraded": False,
    }
    if multimodal_content:
        state["multimodal_content"] = multimodal_content
        state["has_multimodal"] = True
    return state
