"""Targeted regressions for the P0 follow-up review findings."""

from __future__ import annotations

import pytest

from core.hitl.gate import is_withdrawal_intent
from evaluation.agent_eval.v2_env import FixtureErpAdapter


@pytest.mark.unit
def test_withdrawal_intent_does_not_match_generic_undo_order():
    # M3: generic "撤销订单/收回" must NOT trigger approval withdrawal.
    assert is_withdrawal_intent("撤销订单") is False
    assert is_withdrawal_intent("收回刚才的话") is False
    assert is_withdrawal_intent("取消订单") is False
    # Explicit retraction of a pending request must match.
    assert is_withdrawal_intent("算了，我再想想，先撤回。") is True
    assert is_withdrawal_intent("撤销申请") is True
    assert is_withdrawal_intent("不退了") is True


@pytest.mark.unit
async def test_refund_eligibility_unshipped_is_ineligible_with_cancel_hint():
    # M4: unshipped orders are not "unknown"; they are ineligible with a
    # status-specific reason that matches the fixture gold.
    adapter = FixtureErpAdapter()
    adapter.set_case_world(
        {
            "orders": [
                {
                    "order_id": "ORD20260290009",
                    "customer_id": "C1",
                    "total": 10.0,
                    "status": "待发货",
                    "delivered_on": None,
                }
            ]
        }
    )
    rows = await adapter.query_order(order_id="ORD20260290009")
    assert rows[0]["refund_eligible"] is False
    assert "取消订单" in rows[0]["refund_eligibility_reason"]
