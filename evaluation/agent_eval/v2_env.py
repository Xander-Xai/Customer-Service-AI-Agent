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
from typing import Any

from evaluation.agent_eval.v2_cases import parse_fixture_fault
from evaluation.agent_eval.v2_fixtures import (
    FIXTURE_VERSION,
    FIXTURES,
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
        if faults:
            self.arm_faults(faults)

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

    def _order_row(self, order: Order) -> dict[str, Any]:
        customer = self._customers.get(order.customer_id)
        return {
            "order_id": order.order_id,
            "customer_id": order.customer_id,
            "customer_name": customer.name if customer else "",
            "items": [
                f"{self._products[item.product_id].name} x{item.quantity}" for item in order.items
            ],
            "total": FIXTURES.order_total(order),
            "status": order.status,
            "tracking": order.tracking,
            "created": order.created_on,
            "delivered_on": order.delivered_on,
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
                "total": FIXTURES.order_total(order),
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
