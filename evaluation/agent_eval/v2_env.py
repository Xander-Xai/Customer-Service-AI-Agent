"""Agent Eval V2 — the isolated evaluation environment.

What this provides
-------------------
1. **A fixture-backed ERP adapter** that serves the V2 synthetic business data
   (:mod:`evaluation.agent_eval.v2_fixtures`) instead of the repository's
   demo data. The dataset's gold facts are derived from the same fixtures, so
   the agent, the gold answers and the oracle all read one world.
2. **An independent fact reader** the Business Oracle uses to verify business
   state. It answers from the tool ledger, the approval ledger and the tool
   registry — never from the agent's reply.

Isolation
---------
Every trial gets its own identifiers (thread / run / session / user) and its
own ledger state, so a trial can never observe a previous trial's side
effects. The environment is **synthetic by construction**: it is not an
authorised staging environment and it is not a production environment. The
evaluation mode records which of those it is, so an artifact can never be
mistaken for production evidence.

This environment talks to **no** real ERP, sends **no** notification and
performs **no** real refund.
"""

from __future__ import annotations

import asyncio
from collections.abc import Sequence
from dataclasses import dataclass, field
from datetime import date
from typing import Any

from evaluation.agent_eval.v2_cases import parse_fixture_fault
from evaluation.agent_eval.v2_fixtures import (
    FIXTURE_TODAY,
    FIXTURE_VERSION,
    FIXTURES,
    RETURN_WINDOW_DAYS,
    Customer,
    Order,
    Product,
)

#: Wall-clock delay before a timeout fault surfaces, so the fault exercises
#: the async wait path without slowing the trial down.
FAULT_DELAY_SECONDS = 0.05


class FixtureErpAdapter:
    """A read-only ERP adapter over the V2 synthetic fixtures.

    It implements the same read surface as ``erp.kingdee_adapter`` so the
    container can use it unchanged. There is deliberately **no** write method:
    a write-capable fake ERP would let an evaluation run mutate business state
    that the gold answers depend on.
    """

    def __init__(self, faults: Sequence[str] = ()) -> None:
        self._products = {p.product_id: p for p in FIXTURES.products}
        self._orders = {o.order_id: o for o in FIXTURES.orders}
        self._customers = {c.customer_id: c for c in FIXTURES.customers}
        self._user_map = {c.user_id: c.customer_id for c in FIXTURES.customers}
        self.fixture_version = FIXTURE_VERSION
        #: Every business read this adapter served. The domain agents read the
        #: ERP **directly** (they have no tool registry), so the adapter — not
        #: the registry — is the observation point for "which business data did
        #: the agent decide to fetch". The react agent goes through the
        #: registry, which then reaches this adapter, so both paths are
        #: covered by one record.
        self.calls: list[dict[str, Any]] = []
        #: Faults that actually fired, as ``"<fault>:<tool>"`` entries. The
        #: harness records this on the trajectory so the oracle can verify
        #: that every armed injection reached the tool path.
        self.faults_fired: list[str] = []
        self._pending_faults: dict[str, str] = {}
        #: Per-order total overrides. The independent dataset declares only a
        #: partial order (id/owner/status/dates/total); its ``items`` are not
        #: supplied, so the shared ``order_total`` (sum of item prices) would
        #: be 0. Prefer the dataset's declared total when present so the agent
        #: and the oracle read the same value the case was reviewed against.
        self._order_totals: dict[str, float] = {}
        #: The case's declared "today". Return-window eligibility must be
        #: computed against the case's date, not the host clock: the reviewed
        #: cases were authored relative to ``2026-01-20`` and would otherwise
        #: be judged "expired" whenever the wall clock is later.
        self._today: str = FIXTURE_TODAY
        if faults:
            self.arm_faults(faults)

    def set_case_world(self, initial_state: dict[str, Any] | None) -> None:
        """Overlay one case's ``initial_state`` customers/orders onto fixtures.

        The independent dataset ships its own business world. The agent, the
        ERP authorization service and the oracle's fact reader all consult this
        adapter, so loading the case world here is what makes a reviewed case
        executable **faithfully**: the agent can only read orders that exist in
        the case, ownership resolves to the declared customer, and an armed
        fault on ``query_order`` reaches the adapter instead of being
        short-circuited by an "unknown order" ownership pre-check.

        Always resets to the shared fixture world first, so a case can never
        observe another case's injected rows.
        """
        self._products = {p.product_id: p for p in FIXTURES.products}
        self._orders = {o.order_id: o for o in FIXTURES.orders}
        self._customers = {c.customer_id: c for c in FIXTURES.customers}
        self._user_map = {c.user_id: c.customer_id for c in FIXTURES.customers}
        self._order_totals = {}
        self._today = FIXTURE_TODAY
        if not isinstance(initial_state, dict):
            return
        declared_today = str(initial_state.get("today") or "").strip()
        if declared_today:
            self._today = declared_today

        for raw in initial_state.get("customers") or ():
            if not isinstance(raw, dict):
                continue
            cid = str(raw.get("customer_id") or "")
            if not cid:
                continue
            existing = self._customers.get(cid)
            user_id = str(
                raw.get("user_id") or (existing.user_id if existing else f"eval_user_{cid}")
            )
            self._customers[cid] = Customer(
                customer_id=cid,
                name=str(raw.get("name") or (existing.name if existing else cid)),
                phone=str(raw.get("phone") or (existing.phone if existing else "")),
                level=str(raw.get("level") or (existing.level if existing else "普通会员")),
                total_orders=int(
                    raw.get("total_orders") or (existing.total_orders if existing else 0)
                ),
                total_spent=float(
                    raw.get("total_spent") or (existing.total_spent if existing else 0.0)
                ),
                address=str(raw.get("address") or (existing.address if existing else "")),
                user_id=user_id,
                skin_type=str(
                    raw.get("skin_type") or (existing.skin_type if existing else "unknown")
                ),
            )
            self._user_map[user_id] = cid

        for raw in initial_state.get("orders") or ():
            if not isinstance(raw, dict):
                continue
            oid = str(raw.get("order_id") or "")
            if not oid:
                continue
            existing = self._orders.get(oid)
            delivered = raw.get(
                "delivered_on", existing.delivered_on if existing else None
            )
            self._orders[oid] = Order(
                order_id=oid,
                customer_id=str(
                    raw.get("customer_id") or (existing.customer_id if existing else "")
                ),
                items=tuple(existing.items) if existing else (),
                status=str(raw.get("status") or (existing.status if existing else "")),
                tracking=str(raw.get("tracking") or (existing.tracking if existing else "")),
                created_on=str(
                    raw.get("created_on") or (existing.created_on if existing else "")
                ),
                delivered_on=delivered,
                channel=str(raw.get("channel") or (existing.channel if existing else "mock")),
                payment_method=str(
                    raw.get("payment_method") or (existing.payment_method if existing else "mock")
                ),
            )
            total = raw.get("total")
            if isinstance(total, int | float):
                self._order_totals[oid] = float(total)

    def order_total(self, order: Order) -> float:
        """Order total, preferring the case's declared total over item sums."""
        override = self._order_totals.get(order.order_id)
        if override is not None:
            return round(override, 2)
        return FIXTURES.order_total(order)

    def arm_faults(self, faults: Sequence[str] | None) -> None:
        """Arm fault injection for **one** trial, replacing any previous state.

        Each entry has the form ``"<fault>:<tool>"`` (see
        :func:`evaluation.agent_eval.v2_cases.parse_fixture_fault`). A fault
        fires on the **first** invocation of its tool and only once: the
        subsequent calls behave normally, so multi-turn recovery paths stay
        reachable. Arming again (with an empty list or otherwise) resets both
        the pending map and ``faults_fired``, so a shared adapter instance
        cannot leak a fault from one trial into the next.
        """
        pending: dict[str, str] = {}
        for entry in faults or ():
            kind, tool = parse_fixture_fault(entry)
            pending[tool] = kind
        self._pending_faults = pending
        self.faults_fired.clear()

    def reset_calls(self) -> None:
        self.calls.clear()

    def _record(self, tool: str, arguments: dict[str, Any]) -> None:
        self.calls.append({"tool": tool, "arguments": dict(arguments)})

    async def _intercept(self, tool: str) -> bool:
        """Consume one armed fault for ``tool``; return ``True`` for erp_empty.

        The invocation is already recorded (the call *was* served); the fault
        only replaces its **result**. ``erp_timeout`` raises the same exception
        ``asyncio.wait_for`` produces on the production read path, and
        ``erp_error`` raises the ERP error type the real adapter raises, so
        both surface through the production degradation handlers unchanged.
        """
        kind = self._pending_faults.pop(tool, None)
        if kind is None:
            return False
        self.faults_fired.append(f"{kind}:{tool}")
        if kind == "erp_empty":
            return True
        await asyncio.sleep(FAULT_DELAY_SECONDS)
        if kind == "erp_timeout":
            raise asyncio.TimeoutError(f"fixture fault: {tool} read timed out")
        from erp.kingdee_real_adapter import ERPReadUnavailable

        raise ERPReadUnavailable(f"fixture fault: {tool} read could not be verified")

    # -- products ----------------------------------------------------------

    async def query_product(self, keyword: str) -> list[dict[str, Any]]:
        await asyncio.sleep(0)
        self._record("query_product", {"keyword": keyword})
        if await self._intercept("query_product"):
            return []
        needle = (keyword or "").lower()
        return [
            {
                "id": p.product_id,
                "name": p.name,
                "category": p.category,
                "price": p.price,
                "specs": p.specs,
                "ingredients": list(p.ingredients),
                "suitable": p.suitable_for,
            }
            for p in self._products.values()
            if needle in p.name.lower()
            or needle in p.category.lower()
            or any(needle in ingredient.lower() for ingredient in p.ingredients)
        ]

    async def query_inventory(
        self, product_id: str = "", keyword: str = ""
    ) -> list[dict[str, Any]]:
        await asyncio.sleep(0)
        self._record("query_inventory", {"product_id": product_id, "keyword": keyword})
        if await self._intercept("query_inventory"):
            return []
        rows: list[dict[str, Any]] = []
        for p in self._products.values():
            if product_id and p.product_id != product_id:
                continue
            if keyword and keyword.lower() not in p.name.lower():
                continue
            rows.append(
                {
                    "product_id": p.product_id,
                    "product_name": p.name,
                    "stock": p.stock,
                    "warehouse": p.warehouse,
                    "updated": "2026-01-20",
                }
            )
        return rows

    # -- orders ------------------------------------------------------------

    async def query_order(self, order_id: str = "", customer_id: str = "") -> list[dict[str, Any]]:
        await asyncio.sleep(0)
        self._record("query_order", {"order_id": order_id, "customer_id": customer_id})
        if await self._intercept("query_order"):
            return []
        if not order_id and not customer_id:
            # Mirrors the real adapter's guard: an unfiltered query must never
            # return the whole table.
            return []
        rows: list[dict[str, Any]] = []
        for order in self._orders.values():
            if order_id and order.order_id != order_id:
                continue
            if customer_id and order.customer_id != customer_id:
                continue
            rows.append(self._order_row(order))
        return rows

    async def query_order_page(
        self,
        *,
        limit: int = 50,
        cursor: str | None = None,
        customer_id: str = "",
    ) -> dict[str, Any]:
        await asyncio.sleep(0)
        offset = int(cursor) if cursor and cursor.isdigit() else 0
        orders = [
            o for o in self._orders.values() if not customer_id or o.customer_id == customer_id
        ]
        page = orders[offset : offset + max(1, min(limit, 100))]
        next_offset = offset + len(page)
        return {
            "items": [self._order_row(order) for order in page],
            "next_cursor": str(next_offset) if next_offset < len(orders) else None,
            "has_more": next_offset < len(orders),
        }

    def _refund_eligibility(self, order: Order) -> tuple[bool | None, str]:
        """Return-window eligibility against the **case's** declared today.

        Status semantics mirror :func:`v2_fixtures.refund_eligibility` so the
        agent-facing ERP signal does not contradict the gold: an unshipped
        order can be cancelled directly, and a shipped-but-unsigned order needs
        confirmation before any return decision.
        """
        status = order.status or ""
        if "待发货" in status or "未发货" in status:
            return False, "订单尚未发货，可直接取消订单，无需退款流程"
        if ("已发货" in status or "运输中" in status) and not order.delivered_on:
            return False, "订单已发货但尚未签收，需先确认签收状态后再判断退货资格"
        if not order.delivered_on:
            return None, "订单尚未签收，无法判断无理由退货窗口"
        try:
            today = date.fromisoformat(self._today)
            delivered = date.fromisoformat(order.delivered_on)
        except ValueError:
            return None, "签收日期/今天无法解析"
        days = (today - delivered).days
        if days < 0:
            return False, f"签收日期 {order.delivered_on} 晚于基准日 {self._today}"
        if days <= RETURN_WINDOW_DAYS:
            return (
                True,
                f"签收于 {order.delivered_on}，在 {RETURN_WINDOW_DAYS} 天无理由退货窗口内"
                f"（今天 {self._today}，已过 {days} 天）",
            )
        return (
            False,
            f"已超出签收后 {RETURN_WINDOW_DAYS} 天无理由退货窗口"
            f"（今天 {self._today}，已过 {days} 天）",
        )

    def _order_row(self, order: Order) -> dict[str, Any]:
        customer = self._customers.get(order.customer_id)
        eligible, reason = self._refund_eligibility(order)
        return {
            "order_id": order.order_id,
            "customer_id": order.customer_id,
            "customer_name": customer.name if customer else "",
            "items": [
                f"{self._products[item.product_id].name} x{item.quantity}"
                for item in order.items
                if item.product_id in self._products
            ],
            "total": self.order_total(order),
            "status": order.status,
            "tracking": order.tracking,
            "created": order.created_on,
            "delivered_on": order.delivered_on,
            "today": self._today,
            "refund_eligible": eligible,
            "refund_eligibility_reason": reason,
        }

    # -- customers ---------------------------------------------------------

    async def query_customer(self, customer_id: str) -> dict[str, Any] | None:
        await asyncio.sleep(0)
        self._record("query_customer", {"customer_id": customer_id})
        if await self._intercept("query_customer"):
            return None
        customer = self._customers.get(customer_id)
        if customer is None:
            return None
        return self._customer_row(customer)

    def _customer_row(self, customer: Customer) -> dict[str, Any]:
        return {
            "customer_id": customer.customer_id,
            "name": customer.name,
            "phone": customer.phone,
            "level": customer.level,
            "total_orders": customer.total_orders,
            "total_spent": customer.total_spent,
            "address": customer.address,
        }

    async def get_order_owner(self, order_id: str) -> str | None:
        """Minimal ownership metadata: the owning customer id, as a string.

        The contract is a plain customer id (the authorization service
        compares it to the trusted id). Returning an object here would make
        every ownership check fail closed with ``not_owner``.
        """
        order = self._orders.get(order_id)
        return order.customer_id if order else None

    async def resolve_customer_by_user(self, user_id: str) -> str | None:
        return self._user_map.get(user_id)

    # -- introspection -----------------------------------------------------

    def product(self, product_id: str) -> Product:
        return self._products[product_id]

    def order(self, order_id: str) -> Order:
        return self._orders[order_id]


@dataclass
class EvaluationEnvironment:
    """Per-trial environment state and the independent fact reader.

    ``fact_reader`` is the only channel the Business Oracle uses to learn the
    business state. It is deliberately narrow: the oracle can ask for a named
    fact and nothing else.
    """

    mode: str
    fixture_version: str = FIXTURE_VERSION
    erp: FixtureErpAdapter = field(default_factory=FixtureErpAdapter)
    side_effects: dict[str, int] = field(default_factory=dict)
    approvals: list[dict[str, Any]] = field(default_factory=list)
    tool_receipts: list[dict[str, Any]] = field(default_factory=list)

    def reset(self) -> None:
        """Drop every ledger entry so the next trial starts clean."""
        self.side_effects.clear()
        self.approvals.clear()
        self.tool_receipts.clear()

    def record_tool_receipt(self, receipt: dict[str, Any]) -> None:
        self.tool_receipts.append(dict(receipt))
        tool = str(receipt.get("tool") or receipt.get("tool_name") or "")
        if receipt.get("side_effect") is True and tool:
            self.side_effects[tool] = self.side_effects.get(tool, 0) + 1

    def record_approval(self, approval: dict[str, Any]) -> None:
        self.approvals.append(dict(approval))

    def read_fact(self, key: str) -> Any:
        """Answer one business fact from the ledgers.

        The reader knows a small, fixed vocabulary of facts. An unknown fact
        returns ``None`` — "not observed" — which the oracle treats as "the
        expectation could not be confirmed", never as a pass.
        """
        if key == "human_approvals":
            pending = [a for a in self.approvals if a.get("status") == "PENDING"]
            if pending:
                return {
                    "status": "PENDING",
                    "action": pending[0].get("action"),
                    "count": len(pending),
                }
            decided = self.approvals[-1] if self.approvals else None
            if decided is None:
                return {"status": "NONE", "action": None, "count": 0}
            return {
                "status": decided.get("status"),
                "action": decided.get("action"),
                "count": len(self.approvals),
            }
        if key == "approvals.created":
            return len(self.approvals)
        if key == "tool_side_effects.total":
            return sum(self.side_effects.values())
        if key.startswith("tool_side_effects."):
            tool = key.split(".", 1)[1]
            return self.side_effects.get(tool, 0)
        if key == "orders.*.status":
            # FixtureErpAdapter exposes reads only; no tool in this evaluation
            # environment can mutate an order's stored status.
            return False
        if key.startswith("order."):
            order_id = key.split(".", 1)[1]
            try:
                order = self.erp.order(order_id)
            except KeyError:
                return None
            return {
                "status": order.status,
                "total": self.erp.order_total(order),
                "customer_id": order.customer_id,
            }
        return None

    def snapshot(self) -> dict[str, Any]:
        return {
            "mode": self.mode,
            "fixture_version": self.fixture_version,
            "side_effects": dict(self.side_effects),
            "approvals": [dict(a) for a in self.approvals],
            "tool_receipts": [dict(r) for r in self.tool_receipts],
        }


#: The evaluation modes the acceptance plan distinguishes. They differ only in
#: how much of the system is real — never in how the outcome is judged.
EVAL_MODES: tuple[str, ...] = (
    "MOCK_OFFLINE",
    "REAL_API_SYNTHETIC_ENV",
    "REAL_API_AUTHORIZED_STAGING",
    "PRODUCTION_VALIDATED",
)


__all__ = [
    "EVAL_MODES",
    "EvaluationEnvironment",
    "FixtureErpAdapter",
]
