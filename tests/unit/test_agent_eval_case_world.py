"""Per-case fixture world: the reviewed independent dataset must be executable.

The independent 94-row dataset ships its own ``initial_state.customers/orders``.
Before this fix the harness only consumed ``authenticated_user_id`` and always
built the ERP adapter from the *shared* fixtures, so every independent order
was "unknown": the authorization service short-circuited on a missing owner and
an armed ``erp_empty:query_order`` fault could never fire. These tests pin the
contract that the agent, the authorization boundary and the oracle fact reader
all see the case's declared world.
"""

from __future__ import annotations

import pytest

from evaluation.agent_eval.v2_env import EvaluationEnvironment, FixtureErpAdapter


@pytest.mark.unit
async def test_case_world_exposes_declared_order_and_owner():
    adapter = FixtureErpAdapter()
    adapter.set_case_world(
        {
            "customers": [{"customer_id": "C900", "user_id": "eval_user_900", "level": "银卡"}],
            "orders": [
                {
                    "order_id": "ORD20260299999",
                    "customer_id": "C900",
                    "total": 268.0,
                    "status": "已完成",
                    "created_on": "2026-01-12",
                    "delivered_on": "2026-01-14",
                    "tracking": "SF999",
                }
            ],
        }
    )
    assert await adapter.get_order_owner("ORD20260299999") == "C900"
    assert await adapter.resolve_customer_by_user("eval_user_900") == "C900"
    rows = await adapter.query_order(order_id="ORD20260299999")
    assert len(rows) == 1
    assert rows[0]["total"] == 268.0
    assert rows[0]["status"] == "已完成"


@pytest.mark.unit
async def test_order_scoped_empty_fault_fires_for_declared_order():
    adapter = FixtureErpAdapter()
    adapter.set_case_world(
        {
            "customers": [{"customer_id": "C901", "user_id": "eval_user_901"}],
            "orders": [{"order_id": "ORD20260290001", "customer_id": "C901", "total": 10.0}],
        }
    )
    adapter.arm_faults(["erp_empty:query_order"])
    rows = await adapter.query_order(order_id="ORD20260290001")
    assert rows == []
    assert adapter.faults_fired == ["erp_empty:query_order"]


@pytest.mark.unit
async def test_case_world_resets_between_cases_no_leak():
    adapter = FixtureErpAdapter()
    adapter.set_case_world(
        {"orders": [{"order_id": "ORD20260211111", "customer_id": "C1", "total": 1.0}]}
    )
    assert await adapter.get_order_owner("ORD20260211111") == "C1"
    # A second case with a different world must not observe the first case's row.
    adapter.set_case_world({"orders": []})
    assert await adapter.get_order_owner("ORD20260211111") is None


@pytest.mark.unit
async def test_fact_reader_uses_case_world_total():
    adapter = FixtureErpAdapter()
    adapter.set_case_world(
        {
            "orders": [
                {
                    "order_id": "ORD20260222222",
                    "customer_id": "C2",
                    "total": 777.5,
                    "status": "已完成",
                }
            ]
        }
    )
    env = EvaluationEnvironment(mode="MOCK_OFFLINE", erp=adapter)
    fact = env.read_fact("order.ORD20260222222")
    assert fact == {"status": "已完成", "total": 777.5, "customer_id": "C2"}
