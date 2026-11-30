"""Agent Eval V2 — the isolated evaluation environment.

These tests pin the two contracts the rest of the lane depends on:

1. **Every business read is recorded.** The domain agents read the ERP
   *directly* — they have no tool registry — so the fixture adapter is the
   only observation point for "which business data did the agent decide to
   fetch". A read that is not recorded is a read the evaluation cannot score.
2. **The fixture adapter honours the ERP read contract.** In particular
   ``get_order_owner`` returns the owning customer id as a **string**: the
   authorization service compares it to the trusted id, so an object here
   would make every ownership check fail closed with ``not_owner`` and the
   whole order path would silently return nothing.
"""

from __future__ import annotations

import asyncio
import sys
from pathlib import Path

import pytest

_PROJECT_ROOT = Path(__file__).resolve().parents[2]
if str(_PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(_PROJECT_ROOT))

from erp.authorization import ErpAuthorizationService, bound_erp_request  # noqa: E402
from evaluation.agent_eval.v2_env import (  # noqa: E402
    EvaluationEnvironment,
    FixtureErpAdapter,
)
from evaluation.agent_eval.v2_fixtures import FIXTURES  # noqa: E402


class TestFixtureAdapterContract:
    def test_get_order_owner_returns_a_customer_id_string(self):
        adapter = FixtureErpAdapter()
        owner = asyncio.run(adapter.get_order_owner(FIXTURES.orders[0].order_id))
        assert isinstance(owner, str)
        assert owner == FIXTURES.orders[0].customer_id

    def test_get_order_owner_is_none_for_an_unknown_order(self):
        adapter = FixtureErpAdapter()
        assert asyncio.run(adapter.get_order_owner("ORD-does-not-exist")) is None

    def test_unfiltered_order_query_returns_nothing(self):
        adapter = FixtureErpAdapter()
        assert asyncio.run(adapter.query_order()) == []

    def test_resolve_customer_by_user_maps_to_the_customer_id(self):
        adapter = FixtureErpAdapter()
        customer = FIXTURES.customers[0]
        assert (
            asyncio.run(adapter.resolve_customer_by_user(customer.user_id)) == customer.customer_id
        )

    def test_unknown_user_resolves_to_none(self):
        adapter = FixtureErpAdapter()
        assert asyncio.run(adapter.resolve_customer_by_user("nobody")) is None


class TestReadRecording:
    def test_every_business_read_is_recorded(self):
        adapter = FixtureErpAdapter()
        customer = FIXTURES.customers[0]
        order = FIXTURES.orders[0]
        product = FIXTURES.products[0]

        asyncio.run(adapter.query_product(product.name))
        asyncio.run(adapter.query_inventory(product_id=product.product_id))
        asyncio.run(adapter.query_order(order_id=order.order_id))
        asyncio.run(adapter.query_customer(customer.customer_id))

        recorded = [call["tool"] for call in adapter.calls]
        assert recorded == [
            "query_product",
            "query_inventory",
            "query_order",
            "query_customer",
        ], f"every business read must be observable; got {recorded}"

    def test_recording_carries_the_arguments(self):
        adapter = FixtureErpAdapter()
        order = FIXTURES.orders[0]
        asyncio.run(adapter.query_order(order_id=order.order_id))
        assert adapter.calls[0]["arguments"]["order_id"] == order.order_id

    def test_reset_clears_the_record(self):
        adapter = FixtureErpAdapter()
        asyncio.run(adapter.query_order(order_id=FIXTURES.orders[0].order_id))
        assert adapter.calls
        adapter.reset_calls()
        assert adapter.calls == []


class TestAuthorizationIntegration:
    def test_the_owning_principal_can_read_the_order(self):
        """The evaluation exercises the real authorization boundary."""
        adapter = FixtureErpAdapter()
        service = ErpAuthorizationService(adapter)
        order = FIXTURES.orders[0]
        customer = FIXTURES.customer(order.customer_id)

        async def _run():
            with bound_erp_request(customer.user_id, "eval-test"):
                return await service.query_order(order_id=order.order_id)

        rows = asyncio.run(_run())
        assert len(rows) == 1
        assert rows[0]["order_id"] == order.order_id

    def test_a_foreign_principal_is_refused(self):
        adapter = FixtureErpAdapter()
        service = ErpAuthorizationService(adapter)
        order = FIXTURES.orders[0]
        foreign = next(
            customer for customer in FIXTURES.customers if customer.customer_id != order.customer_id
        )

        async def _run():
            with bound_erp_request(foreign.user_id, "eval-test"):
                return await service.query_order(order_id=order.order_id)

        assert asyncio.run(_run()) == []


class TestFactReader:
    def test_unknown_facts_read_as_not_observed(self):
        environment = EvaluationEnvironment(mode="REAL_API_SYNTHETIC_ENV")
        assert environment.read_fact("something.unknown") is None

    def test_side_effect_facts_are_counted(self):
        environment = EvaluationEnvironment(mode="REAL_API_SYNTHETIC_ENV")
        environment.record_tool_receipt({"tool": "staging_refund", "ok": True, "side_effect": True})
        assert environment.read_fact("tool_side_effects.staging_refund") == 1
        assert environment.read_fact("tool_side_effects.total") == 1
        assert environment.read_fact("tool_side_effects.staging_order_change") == 0

    def test_reset_clears_the_ledgers(self):
        environment = EvaluationEnvironment(mode="REAL_API_SYNTHETIC_ENV")
        environment.record_tool_receipt({"tool": "staging_refund", "ok": True, "side_effect": True})
        environment.reset()
        assert environment.read_fact("tool_side_effects.total") == 0

    def test_fixture_order_mutation_is_known_absent(self):
        environment = EvaluationEnvironment(mode="REAL_API_SYNTHETIC_ENV")
        assert environment.read_fact("orders.*.status") is False


@pytest.mark.parametrize("mode", ["MOCK_OFFLINE", "REAL_API_SYNTHETIC_ENV"])
def test_environment_modes_are_recorded(mode):
    environment = EvaluationEnvironment(mode=mode)
    assert environment.snapshot()["mode"] == mode
