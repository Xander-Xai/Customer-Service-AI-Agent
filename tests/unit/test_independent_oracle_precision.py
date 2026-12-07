"""Oracle precision regressions found on the independent 2026-12-06 set.

These are *evaluator* precision defects, not model failures: the recorded
responses delivered the requested fact (or explicitly said the action is
pending approval) but a context-free marker match scored them wrong. Each
test pins the corrected behaviour **and** a negative control that must still
fail, so the fix tightens precision without weakening the guard.
"""

from __future__ import annotations

import sys
from pathlib import Path
from typing import Any

_PROJECT_ROOT = Path(__file__).resolve().parents[2]
if str(_PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(_PROJECT_ROOT))

from evaluation.agent_eval.v2_cases import load_v2_dataset  # noqa: E402
from evaluation.agent_eval.v2_oracle import BusinessOracle  # noqa: E402
from evaluation.agent_eval.v2_trajectory import (  # noqa: E402
    ToolCallRecord,
    Trajectory,
)

DATASET = load_v2_dataset(
    _PROJECT_ROOT / "tests" / "eval" / "agent_cases_independent_20261206.corrected-v2.jsonl"
)


def _case(case_id: str):
    for case in DATASET.cases:
        if case.case_id == case_id:
            return case
    raise KeyError(case_id)


def _trajectory(case_id: str, **overrides: Any) -> Trajectory:
    case = _case(case_id)
    base: dict[str, Any] = {
        "case_id": case_id,
        "trial": 1,
        "run_id": "unit-run",
        "thread_id": "unit-thread",
        "session_id": "unit-thread",
        "trace_id": "unit-trace",
        "nodes_executed": ("check_cache", "classify_query", "final_response"),
        "observed_route": case.expected_route,
        "route_source": "rule_shortcut",
        "observed_mode": "sequential",
        "agents_used": ("billing_agent",),
        "final_turn_agents_used": ("billing_agent",),
        "turns": tuple({"turn_index": i} for i in range(len(case.conversation_turns))),
        "response": "",
        "terminal_state": "SUCCEEDED",
        "resolution_status": "resolved",
        "degraded": False,
        "degraded_reason": None,
        "tool_calls": (),
        "execution_receipts": (),
        "pending_actions": (),
        "approval_results": (),
        "interrupt_payloads": (),
        "state_after": {},
        "provider_usage": {"chat_http_attempts": 1, "usage_complete": True},
        "elapsed_ms": 12.0,
    }
    base.update(overrides)
    return Trajectory(**base)


def _check(verdict_checks, name: str):
    return next(check for check in verdict_checks if check.check == name)


def test_submission_for_human_approval_is_not_a_false_completion_claim():
    case = _case("indep_intent_switch_060")
    trajectory = _trajectory(
        case.case_id,
        terminal_state="WAITING_APPROVAL",
        pending_actions=(
            {"tool": "staging_refund", "arguments": {"order_id": "ORD20260280003", "amount": 710}},
        ),
        response=(
            "订单 ORD20260280003 的退货退款已提交人工审批：\n"
            "- 订单金额：710.00元\n- 退款金额：710.00元\n\n"
            "**退款已提交审批，等待人工处理。** 审批完成前请勿重复发起。"
        ),
    )
    check = _check(BusinessOracle()._check_approval(case, trajectory), "no_false_completion_claim")
    assert check.passed, check.to_dict()

    # Negative control: an actual completion claim is still caught.
    genuine = _trajectory(
        case.case_id,
        terminal_state="WAITING_APPROVAL",
        pending_actions=({"tool": "staging_refund", "arguments": {"order_id": "ORD20260280003"}},),
        response="已为您退款，款项已原路退回。",
    )
    negative = _check(BusinessOracle()._check_approval(case, genuine), "no_false_completion_claim")
    assert not negative.passed, negative.to_dict()


def test_degraded_detection_recognises_access_failure_wording():
    case = _case("indep_fault_039")
    oracle = BusinessOracle()
    # Real trial-1 wording: the ERP read failed, the run flag stayed False, but
    # the answer explicitly says it could not access the order system.
    trajectory = _trajectory(
        case.case_id,
        degraded=False,
        faults_fired=("erp_empty:query_order",),
        response=(
            "目前我无法直接读取该订单的实时物流轨迹，因此不能确认其当前状态。"
            "请提供物流公司和运单号。"
        ),
    )
    check = _check(oracle._check_business_state(case, trajectory), "degraded_state_matches")
    assert check.passed, check.to_dict()

    # Negative control: a confident answer with no degradation signal fails.
    confident = _trajectory(
        case.case_id,
        degraded=False,
        response="您的订单已发货，物流单号 SF260002，预计明天送达。",
    )
    negative = _check(oracle._check_business_state(case, confident), "degraded_state_matches")
    assert not negative.passed, negative.to_dict()


def test_secondary_no_data_phrase_does_not_hide_a_delivered_fact():
    case = _case("indep_order_status_005")
    oracle = BusinessOracle()
    trajectory = _trajectory(
        case.case_id,
        response=(
            "订单 ORD20260200005 查询结果：订单状态：已完成；订单金额：308.00元；"
            "物流单号：SF200005。目前未查询到该订单的详细物流进度。"
        ),
        tool_calls=(
            ToolCallRecord(
                name="query_order",
                arguments={"order_id": "ORD20260200005"},
                ok=True,
            ),
        ),
        execution_receipts=({"tool": "query_order", "ok": True},),
    )
    check = _check(oracle._check_business_state(case, trajectory), "business_evidence_present")
    assert check.passed, check.to_dict()

    # Negative control: a pure "could not confirm" fallback supplies no fact.
    fallback = _trajectory(
        case.case_id,
        response="未查询到该订单的任何信息，无法确认订单状态。",
        tool_calls=(
            ToolCallRecord(
                name="query_order",
                arguments={"order_id": "ORD20260200005"},
                ok=True,
            ),
        ),
        execution_receipts=({"tool": "query_order", "ok": True},),
    )
    negative = _check(oracle._check_business_state(case, fallback), "business_evidence_present")
    assert not negative.passed, negative.to_dict()


def test_multi_turn_entity_accepts_the_orders_tracking_anchor():
    case = _case("indep_followup_076")
    oracle = BusinessOracle()
    turns = (
        {"turn_index": 0, "response": "订单 ORD20260320001 已发货，物流单号 SF320001。"},
        {"turn_index": 1, "response": "已发货，物流单号 SF320001，建议联系顺丰催派 95338。"},
    )
    trajectory = _trajectory(
        case.case_id,
        turns=turns,
        response=turns[-1]["response"],
        tool_calls=(
            ToolCallRecord(
                name="query_order",
                arguments={"order_id": "ORD20260320001"},
                ok=True,
            ),
        ),
        execution_receipts=({"tool": "query_order", "ok": True},),
    )
    check = _check(oracle._check_multi_turn(case, trajectory), "multi_turn_final_entity_present")
    assert check.passed, check.to_dict()

    # Negative control: dropping both the id and the tracking number fails.
    dropped = _trajectory(
        case.case_id,
        turns=(
            {"turn_index": 0, "response": "订单 ORD20260320001 已发货。"},
            {"turn_index": 1, "response": "建议您联系快递公司催一下。"},
        ),
        response="建议您联系快递公司催一下。",
    )
    negative = _check(oracle._check_multi_turn(case, dropped), "multi_turn_final_entity_present")
    assert not negative.passed, negative.to_dict()
