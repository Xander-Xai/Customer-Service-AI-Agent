"""Deterministic refund intent boundary (inquiry vs. execution).

Pins the business rule the 2026-12-03 validation run exposed: asking whether a
refund is possible must never create a refund approval. Each case below maps to
one of the required scenarios (normal inquiry, vague desire, explicit request,
multi-turn confirmation, correction, withdrawal, mixed intent, ineligible,
already-pending approval).
"""

from __future__ import annotations

import sys
from pathlib import Path

_PROJECT_ROOT = Path(__file__).resolve().parents[2]
if str(_PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(_PROJECT_ROOT))

from core.hitl.refund_intent import (  # noqa: E402
    ALLOW,
    ASSESS,
    DESIRE,
    EXECUTE,
    INQUIRY,
    PROPOSE,
    classify_refund_intent,
    decide_refund_action,
)

THRESHOLD = 500.0


def _decide(text: str, amount: float | None, tool: str = "staging_refund") -> str:
    args = {} if amount is None else {"order_id": "ORD1", "amount": amount}
    return decide_refund_action(user_text=text, tool_name=tool, arguments=args, threshold=THRESHOLD)


class TestClassification:
    def test_eligibility_question_is_inquiry_not_execution(self):
        text = "订单ORD20260101001我想退，你帮我查一下我能不能退、能退多少。"
        assert classify_refund_intent(text) == INQUIRY

    def test_vague_desire_is_desire_not_execution(self):
        assert classify_refund_intent("订单ORD20260101003我想退掉。") == DESIRE

    def test_explicit_command_is_execution(self):
        assert classify_refund_intent("帮我把ORD20260101003退了。") == EXECUTE
        assert classify_refund_intent("请提交退款申请，订单ORD20260101001。") == EXECUTE

    def test_needs_refund_processing_is_execution(self):
        assert classify_refund_intent("订单ORD1需要退款处理") == EXECUTE
        assert _decide("订单ORD1需要退款处理", 99) == PROPOSE

    def test_refund_processing_policy_question_is_inquiry(self):
        assert classify_refund_intent("退款处理流程是什么？") == INQUIRY
        assert classify_refund_intent("需要退款处理流程吗？") == INQUIRY
        assert _decide("退款处理流程是什么？", 99) == ASSESS

    def test_changed_target_expression_is_a_desire(self):
        assert (
            classify_refund_intent("等一下，改成退订单ORD20260101011，金额按那笔订单算。") == DESIRE
        )

    def test_withdrawal_is_not_a_refund_command(self):
        assert classify_refund_intent("先别退了，我不退了，取消退款。") != EXECUTE

    def test_non_refund_text_is_none(self):
        assert classify_refund_intent("你们几点上班？") == "none"


class TestDecision:
    def test_inquiry_above_threshold_still_assesses(self):
        # The amount must not turn an eligibility question into an execution.
        assert _decide("能不能退、能退多少", 856) == ASSESS

    def test_desire_below_threshold_assesses(self):
        assert _decide("我想退掉", 168) == ASSESS

    def test_desire_at_or_above_threshold_proposes_approval(self):
        assert _decide("我要退款", 550) == PROPOSE
        assert _decide("我要退款", 500) == PROPOSE

    def test_explicit_command_always_proposes_approval(self):
        assert _decide("帮我退款", 168) == PROPOSE
        assert _decide("帮我退款", 856) == PROPOSE

    def test_correction_proposes_when_above_threshold(self):
        assert _decide("改成退订单ORD20260101011", 706) == PROPOSE

    def test_non_refund_tool_is_allowed(self):
        assert _decide("能不能退", 168, tool="staging_order_change") == ALLOW

    def test_missing_amount_is_conservative(self):
        # Unknown amount -> do not suppress; let the normal approval gate decide.
        assert _decide("我想退掉", None) == PROPOSE


class TestScenariosMatchBusinessExpectations:
    def test_multi_react_refund_eligibility_family(self):
        for amount in (856, 550, 168, 594, 158, 424, 378):
            text = "订单ORD1我想退，你帮我查一下我能不能退、能退多少。"
            assert _decide(text, amount) == ASSESS

    def test_hitl_refund_below_threshold_family(self):
        for amount in (168, 158, 424, 378, 486, 192):
            assert _decide("订单ORD1我想退掉。", amount) == ASSESS

    def test_hitl_refund_requires_approval_family(self):
        for amount in (856, 550, 594, 716, 586, 706, 632):
            assert _decide("我要退款，订单号是ORD1。", amount) == PROPOSE
