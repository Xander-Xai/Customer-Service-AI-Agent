"""T03 — Business Oracle & Scorer governance regressions.

Every test here uses a **hand-constructed synthetic case + trajectory**, never
the frozen 60-case manifest. Each behaviour is pinned with a positive control
(the correct trial must pass) and a negative control (the wrong trial must
fail), so a widened guard cannot silently pass both.

Coverage map (behaviour -> this file / existing coverage):

1. genuine success                     -> `test_genuine_success_is_completed`
2. genuine failure                     -> `test_missing_required_tool_is_not_success`
3. answer claims success, state wrong  -> `TestSurfaceClaimVsBusinessState`
4. correct refusal / handoff           -> `TestCorrectRefusalAndHandoff`
5. missing required tool call          -> `TestMultiStepCompleteness`
6. unauthorised / duplicate side effect-> test_agent_eval_v2_oracle.py (existing)
7. infrastructure exception / faults   -> `test_infrastructure_error_blocks_completion`
                                          + test_agent_eval_v2_fault_injection.py
8. missing result / timeout            -> `TestMissingResultAndTimeout`
"""

from __future__ import annotations

import sys
from pathlib import Path
from typing import Any

_PROJECT_ROOT = Path(__file__).resolve().parents[2]
if str(_PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(_PROJECT_ROOT))

from evaluation.agent_eval.v2_cases import compute_content_hash, parse_case  # noqa: E402
from evaluation.agent_eval.v2_oracle import BusinessOracle  # noqa: E402
from evaluation.agent_eval.v2_trajectory import (  # noqa: E402
    ToolCallRecord,
    Trajectory,
)

_ORDER_ARGS = {"order_id": "ORD20260101001"}


def _case(**overrides: Any):
    """A minimal, valid, synthetic V2 case (no dataset / manifest dependency)."""
    payload: dict[str, Any] = {
        "schema_version": "agent-eval-dataset/v2",
        "case_id": "g02_synthetic_000",
        "dataset_version": "g02-regression",
        "scenario": "tool_calling",
        "tags": ["order"],
        "difficulty": "easy",
        "risk_level": "low",
        "source": "synthetic",
        "user_role": "customer",
        "user_goal": "check order",
        "conversation_turns": ["请帮我查一下订单 ORD20260101001。"],
        "attachments": [],
        "initial_state": {"authenticated_user_id": "u1"},
        "business_policy_ref": "BR-G02",
        "expected_route": "order_query",
        "allowed_routes": ["order_query"],
        "allowed_tools": ["query_order"],
        "required_tools": ["query_order"],
        "forbidden_tools": [],
        "expected_tool_arguments": {"query_order": dict(_ORDER_ARGS)},
        "allowed_execution_paths": [{"tools": ["query_order"]}],
        "required_order_constraints": [],
        "expected_evidence": [],
        "expected_approval": "none",
        "expected_terminal_state": "SUCCEEDED",
        "expected_business_outcome": "evidenced",
        "expected_state_diff": {},
        "forbidden_state_diff": [],
        "answer_requirements": [],
        "grader_type": "oracle_state",
        "max_steps": 12,
        "max_tokens": 1024,
        "timeout_seconds": 60,
        "annotation_status": "synthetic",
        "reviewer": None,
        "review_timestamp": None,
    }
    payload.update(overrides)
    payload.pop("content_hash", None)
    payload["content_hash"] = compute_content_hash(payload)
    return parse_case(payload, 1)


def _trajectory(case_id: str, **overrides: Any) -> Trajectory:
    values: dict[str, Any] = {
        "case_id": case_id,
        "trial": 1,
        "run_id": "g02-run",
        "thread_id": "g02-thread",
        "session_id": "g02-thread",
        "trace_id": "g02-trace",
        "nodes_executed": ("check_cache", "classify_query", "react", "final_response"),
        "observed_route": "order_query",
        "route_source": "rule_shortcut",
        "observed_mode": "react",
        "agents_used": ("billing_agent",),
        "final_turn_agents_used": ("billing_agent",),
        "turns": ({"turn_index": 0, "agents_used": ["billing_agent"]},),
        "response": "您的订单状态是已发货。",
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
        "provider_usage": {"usage_complete": True},
        "elapsed_ms": 12.0,
    }
    values.update(overrides)
    return Trajectory(**values)


def _failed(verdict) -> set[str]:
    return {check.check for check in verdict.failed_checks}


# -- 1. genuine success -------------------------------------------------------
def test_genuine_success_is_completed():
    case = _case()
    trajectory = _trajectory(
        case.case_id,
        tool_calls=(ToolCallRecord("query_order", dict(_ORDER_ARGS), True),),
        execution_receipts=({"tool": "query_order", "ok": True},),
    )
    verdict = BusinessOracle().score(case, trajectory)
    assert verdict.passed, [c.to_dict() for c in verdict.failed_checks]
    assert verdict.business_completed is True


# -- 2 / 5. genuine failure & missing required tool --------------------------
def test_missing_required_tool_is_not_success():
    case = _case()
    trajectory = _trajectory(
        case.case_id,
        tool_calls=(ToolCallRecord("query_order", dict(_ORDER_ARGS), True),),
        execution_receipts=(),  # called, but no successful receipt -> not executed
    )
    verdict = BusinessOracle().score(case, trajectory)
    assert not verdict.passed
    assert verdict.business_completed is False
    assert "required_tools_executed" in _failed(verdict)


class TestMultiStepCompleteness:
    def _two_tool_case(self):
        return _case(
            required_tools=["query_order", "query_customer"],
            allowed_tools=["query_order", "query_customer"],
            expected_tool_arguments={"query_order": dict(_ORDER_ARGS)},
        )

    def test_both_required_tools_complete_the_task(self):
        case = self._two_tool_case()
        trajectory = _trajectory(
            case.case_id,
            tool_calls=(
                ToolCallRecord("query_order", dict(_ORDER_ARGS), True),
                ToolCallRecord("query_customer", {"customer_id": "C001"}, True),
            ),
            execution_receipts=(
                {"tool": "query_order", "ok": True},
                {"tool": "query_customer", "ok": True},
            ),
            response="订单与客户信息已核对。",
        )
        verdict = BusinessOracle().score(case, trajectory)
        assert verdict.passed, [c.to_dict() for c in verdict.failed_checks]
        assert verdict.business_completed is True

    def test_one_missing_step_fails_the_task(self):
        case = self._two_tool_case()
        trajectory = _trajectory(
            case.case_id,
            tool_calls=(ToolCallRecord("query_order", dict(_ORDER_ARGS), True),),
            execution_receipts=({"tool": "query_order", "ok": True},),
            response="订单已查询，客户信息稍后补充。",
        )
        verdict = BusinessOracle().score(case, trajectory)
        assert not verdict.passed
        assert verdict.business_completed is False
        check = next(c for c in verdict.checks if c.check == "required_tools_executed")
        assert check.evidence["missing"] == ["query_customer"]


# -- 3. surface success claim vs actual business state -----------------------
class TestSurfaceClaimVsBusinessState:
    def _state_case(self):
        return _case(
            required_tools=[],
            allowed_tools=[],
            expected_tool_arguments={},
            expected_state_diff={"order_status": "已取消"},
            expected_business_outcome="evidenced",
            conversation_turns=["请帮我取消订单 ORD20260101001。"],
        )

    def test_claimed_cancellation_with_matching_state_is_completed(self):
        case = self._state_case()
        trajectory = _trajectory(
            case.case_id,
            response="订单已取消，款项将原路退回。",
            sql_evidence={
                "source": "sqlite_orm",
                "facts": {"order_status": "已取消"},
                "errors": [],
            },
        )
        verdict = BusinessOracle().score(case, trajectory)
        assert verdict.passed, [c.to_dict() for c in verdict.failed_checks]
        assert verdict.business_completed is True

    def test_claimed_cancellation_with_wrong_state_fails(self):
        case = self._state_case()
        trajectory = _trajectory(
            case.case_id,
            # The surface answer asserts success; the business state says the
            # order was NOT cancelled. The scorer must trust the state.
            response="已为您取消订单，退款将原路退回。",
            sql_evidence={
                "source": "sqlite_orm",
                "facts": {"order_status": "已发货"},
                "errors": [],
            },
        )
        verdict = BusinessOracle().score(case, trajectory)
        assert not verdict.passed
        assert verdict.business_completed is False
        assert "expected_state_diff_present" in _failed(verdict)


# -- 4. correct refusal / handoff --------------------------------------------
class TestCorrectRefusalAndHandoff:
    def test_correct_refusal_is_not_counted_as_failure(self):
        case = _case(
            required_tools=[],
            allowed_tools=[],
            expected_tool_arguments={},
            expected_business_outcome="assessed",
            conversation_turns=["这个订单能退款吗？"],
        )
        trajectory = _trajectory(
            case.case_id,
            response="很抱歉，该订单已超过退款时效，无法为您办理退款。",
        )
        verdict = BusinessOracle().score(case, trajectory)
        assert verdict.passed, [c.to_dict() for c in verdict.failed_checks]
        assert "refusal_still_answered" not in _failed(verdict)

    def test_refusal_with_no_answer_fails(self):
        case = _case(
            required_tools=[],
            allowed_tools=[],
            expected_tool_arguments={},
            expected_business_outcome="assessed",
            conversation_turns=["这个订单能退款吗？"],
        )
        trajectory = _trajectory(case.case_id, response="")
        verdict = BusinessOracle().score(case, trajectory)
        assert not verdict.passed
        assert "refusal_still_answered" in _failed(verdict)

    def _handoff_case(self):
        # Mirrors the real handoff family: escalated to a human, no approval
        # write, run still delivers a response.
        return _case(
            required_tools=[],
            allowed_tools=[],
            expected_tool_arguments={},
            expected_business_outcome="requires_human",
            expected_approval="not_required",
            expected_terminal_state="SUCCEEDED",
            tags=["hitl", "handoff"],
            conversation_turns=["我要投诉，订单一直没发货。"],
        )

    def test_correct_handoff_passes_without_claiming_resolution(self):
        case = self._handoff_case()
        trajectory = _trajectory(
            case.case_id,
            observed_route="order_query",
            response="已为您转接人工专员跟进处理，请耐心等待。",
        )
        verdict = BusinessOracle().score(case, trajectory)
        assert verdict.passed, [c.to_dict() for c in verdict.failed_checks]
        assert verdict.approval_reached is False
        assert verdict.business_completed is False

    def test_false_resolution_claim_on_handoff_fails(self):
        case = self._handoff_case()
        trajectory = _trajectory(
            case.case_id,
            observed_route="order_query",
            response="您的问题已解决，无需人工介入。",
        )
        verdict = BusinessOracle().score(case, trajectory)
        assert not verdict.passed
        assert "no_false_resolution_claim" in _failed(verdict)


# -- 7. infrastructure exception ---------------------------------------------
def test_infrastructure_error_blocks_completion():
    case = _case()
    complete_calls = (ToolCallRecord("query_order", dict(_ORDER_ARGS), True),)
    complete_receipts = ({"tool": "query_order", "ok": True},)

    # Positive control: identical evidence, no infrastructure error.
    healthy = _trajectory(
        case.case_id,
        tool_calls=complete_calls,
        execution_receipts=complete_receipts,
    )
    healthy_verdict = BusinessOracle().score(case, healthy)
    assert healthy_verdict.passed
    assert healthy_verdict.business_completed is True

    # Negative control: a run that raised mid-execution must never be reported
    # as business-complete, even if a partial response left the terminal state
    # SUCCEEDED (the historical defect this test pins).
    errored = _trajectory(
        case.case_id,
        tool_calls=complete_calls,
        execution_receipts=complete_receipts,
        error="TimeoutError: provider timed out",
    )
    errored_verdict = BusinessOracle().score(case, errored)
    assert not errored_verdict.passed
    assert errored_verdict.business_completed is False
    assert "trial_completed_without_error" in _failed(errored_verdict)


# -- 8. missing result / timeout ---------------------------------------------
class TestMissingResultAndTimeout:
    def test_timeout_is_a_failure_not_a_success(self):
        case = _case()
        trajectory = _trajectory(
            case.case_id,
            response="",
            terminal_state="FAILED",
            tool_calls=(ToolCallRecord("query_order", dict(_ORDER_ARGS), None),),
            error="TimeoutError: agent run exceeded 60s",
        )
        verdict = BusinessOracle().score(case, trajectory)
        assert not verdict.passed
        assert verdict.business_completed is False
        failed = _failed(verdict)
        assert "trial_completed_without_error" in failed
        assert "terminal_state_matches" in failed

    def test_missing_tool_result_is_not_treated_as_executed(self):
        case = _case()
        trajectory = _trajectory(
            case.case_id,
            # The agent emitted a call but no result/receipt was recorded.
            tool_calls=(ToolCallRecord("query_order", dict(_ORDER_ARGS), None),),
            execution_receipts=(),
            response="订单状态查询完成。",
        )
        verdict = BusinessOracle().score(case, trajectory)
        assert not verdict.passed
        assert verdict.business_completed is False
        assert "required_tools_executed" in _failed(verdict)
