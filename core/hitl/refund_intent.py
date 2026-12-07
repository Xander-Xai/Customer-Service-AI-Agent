"""Deterministic refund intent gate (inquiry vs. execution).

Why this module exists
----------------------
A user asking *whether* a refund is possible ("能不能退、能退多少") is not
authorising a refund submission. The 2026-12-03 validation run showed the
model over-acting: 7/7 ``multi_react_refund_eligibility`` cases and 5/6
``hitl_refund_below_threshold`` cases created a refund approval the user never
asked for. A prompt reminder alone is not a boundary — the model can ignore
it. This module turns the business rule into a deterministic pre-execution
decision:

* **inquiry** (eligibility / amount / policy / process) → assess only, never
  propose or execute a refund;
* **execute** (an explicit command such as "帮我退款", "提交退款") → follow the
  normal HITL path;
* **desire** ("我想退", "我要退款") → above the approval threshold follow the
  HITL path, below it treat as an eligibility assessment (never auto-execute an
  irreversible action without an explicit command).

The threshold is a documented business rule (default ¥500, see
``core.config.REFUND_APPROVAL_THRESHOLD``); it is not a scoring hack. The gate
never executes a side effect on its own: the only "execute-adjacent" outcome it
produces is "propose", which still goes through the human approval gate.
"""

from __future__ import annotations

import re
from typing import Any

#: Explicit execution commands. Each alternative requires the refund action to
#: sit directly after the command verb (optionally through "把 …"), so an
#: inquiry such as "帮我查一下能不能退款" is **not** matched.
_EXECUTE_RE = re.compile(
    r"(?:帮我|给我|替我|直接|马上|立刻|现在就|确认|同意)"
    r"(?:把[^。！？!?]{0,24})?"
    r"(?:退款|退了|退掉|退货|退钱|退给|办理退款)"
    r"|(?:提交|发起|申请)(?:退款|退货|退单)"
    r"|退款(?:吧|了)"
)

#: Eligibility / amount / policy questions. These request information, not an
#: action; they take precedence over a weak "我想退" desire.
_INQUIRY_RE = re.compile(
    r"能不能退|可不可以退|可以退吗|能否退|是否可退|是否支持退|能退吗|能退多少|"
    r"可以退多少钱|退多少|退多少钱|退款资格|有没有资格|符不符合|符合条件|"
    r"退款政策|退款流程|退款处理流程|退款处理规则|"
    r"怎么退|如何退|退的条件|能不能申请|可以申请吗|咨询"
)

#: A refund desire without an explicit execution command.
_DESIRE_RE = re.compile(r"我想退|我要退|想退款|要退款|退掉|退订单|退货|退款|退钱")

#: An explicit "process/execute the refund" instruction. Both word orders are
#: commands when they answer a request ("需要退款处理"); a policy question
#: ("退款处理流程") must stay on the inquiry path.
_PROCESS_RE = re.compile(
    r"处理退款|办理退款|执行退款|进行退款|处理退货|办理退货"
    r"|(?:需要|需|请|要|请求|希望)\s*退款(?:处理|申请|办理)"
    r"(?!\s*(?:流程|规则|条件|资格|吗|呢))"
)

#: A concrete amount ("856 元", "¥99"). A request that names the exact amount is
#: an execution instruction, not a vague "I might want to return it".
_AMOUNT_RE = re.compile(r"\d+(?:\.\d+)?\s*(?:元|块|RMB|rmb)|[¥￥]\s*\d")

INQUIRY = "inquiry"
EXECUTE = "execute"
DESIRE = "desire"
NONE = "none"

PROPOSE = "propose"
ASSESS = "assess"
ALLOW = "allow"
#: Suppress and degrade: the order/customer read failed or timed out, so
#: eligibility and ownership cannot be verified. Never turn an unverifiable
#: request into an approval.
DEFER = "defer"

#: High-risk tools whose execution object must be explicit in the user's own
#: turn. Creating a pending approval is itself a business proposal, so an
#: ambiguous request ("我要退款") must be clarified, not turned into one or many
#: approvals for objects the user never named.
OBJECT_REQUIRED_TOOLS = frozenset({"staging_refund", "staging_order_change"})

#: Explicit business-object identifiers in the user's own turn. Accepts the
#: synthetic ``ORD...`` form and any alphanumeric identifier containing a digit
#: (e.g. ``HITL-WD-1``) so a real ERP order id is not silently rejected.
ORDER_ID_RE = re.compile(r"[A-Za-z][A-Za-z0-9_-]*\d[A-Za-z0-9_-]*")


def extract_object_ids(text: str | None) -> list[str]:
    return ORDER_ID_RE.findall(text or "")


def object_is_explicit(user_text: str | None, order_id: str | None) -> bool:
    """Whether the proposed object id appears as a whole token in the user turn."""
    candidate = (order_id or "").strip()
    if not candidate:
        return False
    pattern = re.compile(
        rf"(?<![A-Za-z0-9_-]){re.escape(candidate)}(?![A-Za-z0-9_-])", re.IGNORECASE
    )
    return bool(pattern.search(user_text or ""))


def classify_refund_intent(text: str | None) -> str:
    """Classify one user turn into ``execute`` / ``inquiry`` / ``desire`` / ``none``."""
    normalized = (text or "").strip()
    if not normalized:
        return NONE
    if _EXECUTE_RE.search(normalized) or _PROCESS_RE.search(normalized):
        return EXECUTE
    # An eligibility question always wins over an incidental amount/verb
    # ("订单856元能退吗" is a question, not a submission).
    if _INQUIRY_RE.search(normalized):
        return INQUIRY
    if _AMOUNT_RE.search(normalized) and _DESIRE_RE.search(normalized):
        return EXECUTE
    if _DESIRE_RE.search(normalized):
        return DESIRE
    return NONE


def _coerce_amount(arguments: dict[str, Any] | None) -> float | None:
    if not arguments:
        return None
    for key in ("amount", "refund_amount", "total", "total_amount"):
        value = arguments.get(key)
        if value is None:
            continue
        try:
            return float(value)
        except (TypeError, ValueError):
            continue
    return None


def decide_refund_action(
    *,
    user_text: str | None,
    tool_name: str,
    arguments: dict[str, Any] | None,
    threshold: float,
) -> str:
    """Return ``propose`` (normal HITL), ``assess`` (suppress), or ``allow``.

    Only refund submissions are gated; any other tool is ``allow``. ``assess``
    means "do not execute and do not create an approval" — the agent must answer
    the eligibility question from the already-read order data.
    """
    if tool_name in OBJECT_REQUIRED_TOOLS:
        argument_order_id = str((arguments or {}).get("order_id") or "").strip()
        if not object_is_explicit(user_text, argument_order_id):
            # No explicit object in the user's turn (or the model proposed an
            # object the user did not name): clarify instead of creating one or
            # more high-risk approvals (the 051 over-approval defect).
            return ASSESS
        amount = _coerce_amount(arguments)
        if amount is not None and amount <= 0:
            return ASSESS
        if tool_name == "staging_order_change":
            return PROPOSE

    if tool_name != "staging_refund":
        return ALLOW

    intent = classify_refund_intent(user_text)
    if intent == INQUIRY:
        return ASSESS
    if intent == EXECUTE:
        return PROPOSE
    if intent == DESIRE:
        amount = _coerce_amount(arguments)
        if amount is not None and threshold > 0 and amount < threshold:
            return ASSESS
        return PROPOSE
    return ALLOW


def assessment_message() -> str:
    """Tool message that steers the model to answer instead of submitting."""
    return (
        "退款操作未提交：用户目前只是在咨询退款资格/金额，或金额低于需要审批的业务门槛。"
        "请基于已查询到的订单信息，直接回答退款资格与可退金额；"
        "不要再次调用 staging_refund，也不要声称已提交或已退款。"
    )


def clarification_message() -> str:
    """Tool message for an ambiguous high-risk request with no explicit object."""
    return (
        "高风险操作未提交：用户本轮没有明确指定要处理的订单或业务对象。"
        "请先询问用户具体是哪一个订单（提供订单号），不要自行猜测，"
        "也不要一次为多个订单创建审批。"
    )


def degraded_read_message() -> str:
    """Tool message when the order/customer read failed or timed out.

    A refund whose eligibility and ownership could not be verified must not
    become a pending approval. The model is told to degrade honestly instead.
    """
    return (
        "高风险操作未提交：本次订单/客户信息读取失败或超时，无法核实退款资格、"
        "订单归属与可退金额。请如实告知用户系统暂时无法核实，请稍后重试或转人工处理；"
        "不要创建审批，也不要声称已提交或已退款。"
    )


__all__ = [
    "ALLOW",
    "ASSESS",
    "DEFER",
    "DESIRE",
    "EXECUTE",
    "INQUIRY",
    "NONE",
    "PROPOSE",
    "assessment_message",
    "OBJECT_REQUIRED_TOOLS",
    "ORDER_ID_RE",
    "assessment_message",
    "extract_object_ids",
    "object_is_explicit",
    "clarification_message",
    "degraded_read_message",
    "classify_refund_intent",
    "decide_refund_action",
]
