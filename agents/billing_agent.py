"""
账单专家智能体（v3.4 精简版）
"""

import re
from typing import Any

from .base_agent import BaseAgent


def _sanitize_pii(data: dict) -> dict:
    """脱敏敏感个人信息，防止 PII 泄露到第三方 LLM"""
    import copy

    sanitized = copy.deepcopy(data)
    # 脱敏手机号: 138****8888
    phone = sanitized.get("phone", sanitized.get("mobile", ""))
    if phone:
        phone_str = str(phone)
        if len(phone_str) >= 7:
            sanitized["phone"] = phone_str[:3] + "****" + phone_str[-4:]
        else:
            sanitized["phone"] = "****"
    # 脱敏地址: 保留到区/县级别
    address = sanitized.get("address", "")
    if address:
        addr_str = str(address)
        parts = addr_str.split()
        if len(parts) > 2:
            sanitized["address"] = " ".join(parts[:2]) + " ..."
        elif len(parts) > 1:
            sanitized["address"] = parts[0] + " ..."
        else:
            sanitized["address"] = "..."
    # 消费总额转为范围
    total = sanitized.get("total_spent", sanitized.get("total_amount", 0))
    if isinstance(total, int | float):
        if total < 1000:
            sanitized["total_spent"] = "< 1,000"
        elif total < 5000:
            sanitized["total_spent"] = "1,000 - 5,000"
        elif total < 10000:
            sanitized["total_spent"] = "5,000 - 10,000"
        else:
            sanitized["total_spent"] = "> 10,000"
    return sanitized


_SYSTEM_PROMPT = """你是{self_name}，专门负责{self_role}。
专业领域：{self_expertise}

请根据客户的订单/账单问题提供专业解答：
1. 查询订单状态和物流信息
2. 说明退款/退货流程和时效
3. 解答发票和支付相关问题

回答要准确、专业，涉及金额和时间的信息要具体明确。"""

#: 退款/退货等售后请求需要走可调用工具的路径，才能发起受审批保护的写操作。
_BILLING_TOOL_PROMPT = """你是{self_name}，专门负责{self_role}。
专业领域：{self_expertise}

处理退款/退货请求时：
1. 先用 query_order 查询订单状态、金额、签收时间，确认是否在退货窗口内
2. 如用户明确要求退款且符合政策（已签收、在 7 天窗口内），直接调用 staging_refund
   提交退款（order_id + amount = 订单总额），不要反复追问退款原因或要求用户再次确认；
   该操作会被系统摘出并等待人工审批，你必须明确告知客户「已提交审批，等待人工处理」
3. 不得在未获批准前声称「已退款」或「退款已完成」
4. 如不符合政策，说明原因并给出可行的下一步
5. **不符合退款条件时绝对不要调用 staging_refund 或 staging_order_change**：
   - 订单状态为「待发货/未发货」（尚未签收）时，说明可直接在订单页取消，无需退款流程；
     不要替用户提交取消/改单审批，只给出可执行的操作说明
   - 订单状态为「已发货/运输中」（尚未签收）时，说明需先确认签收状态再判断退货资格；
     不要提交退款或改单审批
   - 已超过 7 天无理由退货窗口时，说明超期并给出可行方案
   - 只有在订单已签收且在窗口内、用户明确要求退款时，才提交退款审批
6. 用户说「先别退了 / 不退了 / 取消退款」时，明确确认不再提交退款，不得再调用
   staging_refund 或 staging_order_change，也不得声称退款已提交或已完成

工具参数要求：query_order 只填订单号；staging_refund 填订单号和金额（金额取订单总额）。
回答要准确、专业。"""


#: 本人资料查询（会员等级/地址/资料）。身份必须来自可信 principal，而非文本声明。
_SELF_PROFILE_RE = re.compile(
    r"我的(会员|等级|资料|地址|手机|信息|积分|账户)|会员等级|收货地址|我的账户"
)


class BillingAgent(BaseAgent):
    def __init__(self, llm=None):
        super().__init__(
            name="账单专家",
            role="财务、订单和账单问题处理",
            expertise=["退款处理", "订单查询", "发票管理", "物流跟踪", "支付问题"],
            llm=llm,
        )

    async def process(self, state: dict[str, Any]) -> dict[str, Any]:
        customer_query = state["customer_query"]

        erp_data = await self._safe_erp_query(
            lambda: self._query_erp(customer_query, user_id=state.get("user_id")), state=state
        )
        if erp_data:
            await self._write_blackboard("erp.order_data", erp_data, ttl=300)

        # v5.5: LLM 不可用时 fallback 中包含已查询到的 ERP 数据
        fallback_with_erp = "抱歉，处理账单问题时遇到系统错误，请稍后重试。"
        if erp_data:
            fallback_with_erp = (
                "已查询到您的订单信息，但系统暂时无法生成完整回复。\n"
                f"{erp_data}\n\n"
                "请稍后重试，或联系人工客服处理。"
            )

        # 退款/退货请求需要能发起受审批保护的写操作。只有配置了工具注册表时
        # 才走工具路径；否则保持原有的只读 ERP + 纯文本流程（不改变默认行为）。
        if (state.get("query_type") == "return_policy") and (
            getattr(self, "tool_registry", None) is not None
        ):
            return await self._process_with_tools(
                state,
                system_prompt=self._format_system_prompt(_BILLING_TOOL_PROMPT),
                extra_context=f"[订单/财务数据]\n{erp_data}" if erp_data else "",
                fallback_response=fallback_with_erp,
                max_tool_rounds=4,
            )

        return await self._process_with_llm(
            state,
            self._format_system_prompt(_SYSTEM_PROMPT),
            extra_context=f"[订单/财务数据]\n{erp_data}" if erp_data else "",
            fallback_response=fallback_with_erp,
        )

    async def _query_erp(self, query: str, user_id: str | None = None) -> str:
        """ERP 订单/客户查询。

        对「我的会员等级/地址」这类**本人资料**查询，身份来自可信的
        ``user_id``（state，由请求边界写入），经权威 user→customer 映射解析出
        本人的 customer_id，再走同一 ERP 授权边界查询。它绝不从用户文本推断
        身份，因此不会扩大对他人的访问（越权仍被授权服务拒绝）。
        """
        results = []
        customer_id = None

        cid_match = re.search(r"C\d{3}", query)
        if cid_match:
            customer_id = cid_match.group()

        self_profile = bool(_SELF_PROFILE_RE.search(query)) and not cid_match
        order_match = re.search(r"ORD\d+", query)
        if order_match:
            orders = await self.erp.query_order(order_id=order_match.group())
        elif customer_id:
            orders = await self.erp.query_order(customer_id=customer_id)
        elif self_profile and user_id:
            # Authenticated self-service: resolve the caller's own id; do not
            # page through other customers' orders.
            customer_id = await self.erp.resolve_customer_by_user(user_id)
            orders = []
        else:
            orders = await self.erp.query_order()
        for o in orders[:3]:
            results.append(
                f"订单: {o.get('order_id', '')} | 状态: {o['status']} "
                f"| 金额: {o['total']}元 | 物流: {o.get('tracking', '无')}"
            )
            if not customer_id and o.get("customer_id"):
                customer_id = o["customer_id"]

        if customer_id:
            customer = await self.erp.query_customer(customer_id)
            if customer:
                sanitized_customer = _sanitize_pii(customer)
                results.append(
                    f"客户: {sanitized_customer.get('name', '')} "
                    f"| 电话: {sanitized_customer.get('phone', '')} "
                    f"| 等级: {sanitized_customer.get('level', '')} "
                    f"| 累计消费: {sanitized_customer.get('total_spent', 0)}元"
                )

        return "\n".join(results) if results else ""
