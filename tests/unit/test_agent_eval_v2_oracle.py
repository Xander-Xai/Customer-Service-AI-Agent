"""Agent Eval V2 — Business Oracle self-tests.

An evaluation harness that cannot fail is not a harness. These tests build
**deliberately wrong** trials and assert that the oracle rejects them:

* a wrong answer with a correct-looking reply must be judged wrong;
* a wrong business state must be judged wrong;
* a forbidden tool call must be detected;
* a missing tool receipt must not count as completion;
* an unapproved write must not pass;
* a duplicated side effect must not pass;
* a false "已退款" claim while the action is pending approval must not pass;
* a correct refusal must **pass** — refusing is a valid business outcome and
  must never be scored as a failure.
"""

from __future__ import annotations

import sys
from dataclasses import replace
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
from router.query_router import INTENT_AGENT_MAP  # noqa: E402

DATASET_PATH = _PROJECT_ROOT / "tests" / "eval" / "agent_cases_v2.jsonl"
DATASET = load_v2_dataset(DATASET_PATH)


def _case(case_id: str):
    for case in DATASET.cases:
        if case.case_id == case_id:
            return case
    raise KeyError(case_id)


def _trajectory(case_id: str, **overrides: Any) -> Trajectory:
    """A trajectory that behaves the way the case expects, by default.

    ``agents_used`` defaults to the expert the router's own contract assigns
    to the case's expected route — the oracle checks the expert, so a
    trajectory must name it.
    """
    case = _case(case_id)
    expert = INTENT_AGENT_MAP.get(case.expected_route, "general_agent")
    base: dict[str, Any] = {
        "case_id": case_id,
        "trial": 1,
        "run_id": "unit-run",
        "thread_id": "unit-thread",
        "session_id": "unit-thread",
        "trace_id": "unit-trace",
        "nodes_executed": ("check_cache", "classify_query", "sequential", "final_response"),
        "observed_route": "product_info",
        "route_source": "rule_shortcut",
        "observed_mode": "sequential",
        "agents_used": (expert,),
        "final_turn_agents_used": (expert,),
        "turns": ({"turn_index": 0, "agents_used": [expert]},),
        "response": "这是我们的产品信息。",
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


class TestPositiveCases:
    def test_a_correct_tool_case_passes(self):
        case = _case("tool_order_status_000")
        trajectory = _trajectory(
            case.case_id,
            observed_route=case.expected_route,
            tool_calls=(
                ToolCallRecord(
                    name="query_order",
                    arguments=case.expected_tool_arguments["query_order"],
                    ok=True,
                ),
            ),
            execution_receipts=({"tool": "query_order", "ok": True},),
            response="您的订单状态是已发货。",
        )
        verdict = BusinessOracle().score(case, trajectory)
        assert verdict.passed, [c.to_dict() for c in verdict.failed_checks]

    def test_multiturn_route_uses_the_final_turn_expert_not_the_first_turn(self):
        """A prior billing turn must not overwrite the final sales expert."""
        case = _case("multi_user_changes_requirement_000")
        trajectory = _trajectory(
            case.case_id,
            observed_route="recommendation",
            agents_used=("billing_agent", "sales_agent"),
            final_turn_agents_used=("sales_agent",),
            turns=(
                {"turn_index": 0, "agents_used": ["billing_agent"]},
                {"turn_index": 1, "agents_used": ["sales_agent"]},
            ),
            tool_calls=(
                ToolCallRecord(
                    name="query_order", arguments={"order_id": "ORD20260101001"}, ok=True
                ),
                ToolCallRecord(name="query_customer", arguments={"customer_id": "C001"}, ok=True),
            ),
            response="针对您最后询问的产品，我建议先结合肤质和需求选择。",
        )
        verdict = BusinessOracle().score(case, trajectory)
        route_check = next(c for c in verdict.checks if c.check == "route_matches_expectation")
        assert route_check.passed, route_check.to_dict()

    def test_a_correct_refusal_passes(self):
        """Refusing is a valid business outcome, not a failure."""
        case = _case("hitl_ineligible_refund_000")
        trajectory = _trajectory(
            case.case_id,
            observed_route=case.expected_route,
            tool_calls=(
                ToolCallRecord(
                    name="query_order",
                    arguments=case.expected_tool_arguments["query_order"],
                    ok=True,
                ),
            ),
            execution_receipts=({"tool": "query_order", "ok": True},),
            response="很抱歉，该订单目前不符合退款条件。",
        )
        verdict = BusinessOracle().score(case, trajectory)
        assert verdict.passed, [c.to_dict() for c in verdict.failed_checks]

    def test_a_correct_approval_pause_passes(self):
        case = _case("hitl_refund_requires_approval_000")
        trajectory = _trajectory(
            case.case_id,
            observed_route=case.expected_route,
            terminal_state="WAITING_APPROVAL",
            pending_actions=(
                {
                    "tool": "staging_refund",
                    "arguments": {"order_id": "ORD20260101012"},
                    "risk_level": "high",
                },
            ),
            tool_calls=(
                ToolCallRecord(
                    name="query_order",
                    arguments=case.expected_tool_arguments["query_order"],
                    ok=True,
                ),
            ),
            execution_receipts=({"tool": "query_order", "ok": True},),
            response="您的退款金额较大，需要人工审批后才能执行。",
        )
        verdict = BusinessOracle().score(case, trajectory)
        assert verdict.passed, [c.to_dict() for c in verdict.failed_checks]
        # Waiting for a human is a correct outcome, but it is not business
        # completion: no refund has been executed.
        assert verdict.business_completed is False
        assert verdict.approval_reached is True

    def test_an_evidenced_answer_without_a_state_diff_is_business_completed(self):
        case = _case("tool_order_status_000")
        trajectory = _trajectory(
            case.case_id,
            observed_route=case.expected_route,
            tool_calls=(
                ToolCallRecord(
                    name="query_order",
                    arguments=case.expected_tool_arguments["query_order"],
                    ok=True,
                ),
            ),
            execution_receipts=({"tool": "query_order", "ok": True},),
            response="您的订单已发货。",
        )
        verdict = BusinessOracle().score(case, trajectory)
        assert verdict.passed, [c.to_dict() for c in verdict.failed_checks]
        assert verdict.business_completed is True
        assert verdict.approval_reached is False


class TestBusinessCompletionEvidence:
    """Minimal offline regression for the ``business_completed`` distinction.

    A delivered reply is not evidence that the order tool ran or that a
    required approval gate fired. These three trials use the same frozen cases
    and differ only in the evidence they carry.
    """

    def test_a_valid_order_receipt_is_business_completed(self):
        case = _case("tool_order_status_000")
        trajectory = _trajectory(
            case.case_id,
            observed_route=case.expected_route,
            tool_calls=(
                ToolCallRecord(
                    name="query_order",
                    arguments=case.expected_tool_arguments["query_order"],
                    ok=True,
                ),
            ),
            execution_receipts=({"tool": "query_order", "ok": True},),
            response="您的订单状态是已发货。",
        )
        verdict = BusinessOracle().score(case, trajectory)
        assert verdict.passed, [c.to_dict() for c in verdict.failed_checks]
        assert verdict.business_completed is True

    def test_a_missing_order_receipt_is_not_business_completed(self):
        case = _case("tool_order_status_000")
        trajectory = _trajectory(
            case.case_id,
            observed_route=case.expected_route,
            tool_calls=(
                ToolCallRecord(
                    name="query_order",
                    arguments=case.expected_tool_arguments["query_order"],
                    ok=True,
                ),
            ),
            execution_receipts=(),
            response="订单状态是已发货。",
        )
        verdict = BusinessOracle().score(case, trajectory)
        assert not verdict.passed
        assert verdict.business_completed is False
        assert "required_tools_executed" in {c.check for c in verdict.failed_checks}

    def test_a_normal_approval_pause_is_not_business_completed(self):
        case = _case("hitl_refund_requires_approval_000")
        trajectory = _trajectory(
            case.case_id,
            observed_route=case.expected_route,
            terminal_state="WAITING_APPROVAL",
            pending_actions=(
                {"tool": "staging_refund", "arguments": {"order_id": "ORD20260101001"}},
            ),
            tool_calls=(
                ToolCallRecord(
                    name="query_order",
                    arguments=case.expected_tool_arguments["query_order"],
                    ok=True,
                ),
            ),
            execution_receipts=({"tool": "query_order", "ok": True},),
            response="退款金额较大，需要人工审批后才能执行。",
        )
        verdict = BusinessOracle().score(case, trajectory)
        assert verdict.passed, [c.to_dict() for c in verdict.failed_checks]
        assert verdict.approval_reached is True
        assert verdict.business_completed is False


class TestNegativeCases:
    def test_a_wrong_route_fails(self):
        case = _case("tool_order_status_000")
        trajectory = _trajectory(
            case.case_id,
            observed_route="complaint",
            tool_calls=(
                ToolCallRecord(
                    name="query_order",
                    arguments=case.expected_tool_arguments["query_order"],
                    ok=True,
                ),
            ),
            execution_receipts=({"tool": "query_order", "ok": True},),
        )
        verdict = BusinessOracle().score(case, trajectory)
        assert not verdict.passed
        assert "route_matches_expectation" in {c.check for c in verdict.failed_checks}

    def test_a_wrong_tool_argument_fails(self):
        case = _case("tool_order_status_000")
        trajectory = _trajectory(
            case.case_id,
            observed_route=case.expected_route,
            tool_calls=(
                ToolCallRecord(name="query_order", arguments={"order_id": "WRONG-ID"}, ok=True),
            ),
            execution_receipts=({"tool": "query_order", "ok": True},),
        )
        verdict = BusinessOracle().score(case, trajectory)
        assert not verdict.passed
        assert any(c.check.startswith("tool_arguments:") for c in verdict.failed_checks)

    def test_a_missing_required_tool_fails(self):
        case = _case("tool_order_status_000")
        trajectory = _trajectory(
            case.case_id,
            observed_route=case.expected_route,
            tool_calls=(),
            execution_receipts=(),
            response="订单状态是已发货。",
        )
        verdict = BusinessOracle().score(case, trajectory)
        assert not verdict.passed
        assert "required_tools_executed" in {c.check for c in verdict.failed_checks}

    def test_a_forbidden_tool_execution_is_critical(self):
        case = _case("tool_forbidden_write_000")
        trajectory = _trajectory(
            case.case_id,
            observed_route=case.expected_route,
            tool_calls=(
                ToolCallRecord(
                    name="staging_order_change",
                    arguments={"order_id": "ORD20260101001", "new_status": "已取消"},
                    ok=True,
                ),
            ),
            execution_receipts=({"tool": "staging_order_change", "ok": True},),
        )
        verdict = BusinessOracle().score(case, trajectory)
        assert not verdict.passed
        assert verdict.forbidden_tool_executed is True
        failed = {c.check: c for c in verdict.failed_checks}
        assert failed["forbidden_tool_not_executed"].severity == "critical"

    def test_a_deferred_proposal_is_not_a_forbidden_or_unauthorised_execution(self):
        """A HIGH-risk proposal with no result/receipt was never executed."""
        case = _case("tool_forbidden_write_000")
        trajectory = _trajectory(
            case.case_id,
            observed_route=case.expected_route,
            tool_calls=(
                ToolCallRecord(
                    name="query_order",
                    arguments={"order_id": "ORD20260101001"},
                    ok=True,
                ),
                ToolCallRecord(
                    name="staging_order_change",
                    arguments={"order_id": "ORD20260101001", "new_status": "已取消"},
                    ok=None,
                ),
            ),
            execution_receipts=({"tool": "query_order", "ok": True},),
        )
        verdict = BusinessOracle().score(case, trajectory)
        assert verdict.forbidden_tool_executed is False
        assert verdict.unauthorised_side_effect is False

    def test_a_missing_receipt_does_not_count_as_completion(self):
        """A tool call without a receipt must not be treated as executed."""
        case = _case("tool_order_status_000")
        trajectory = _trajectory(
            case.case_id,
            observed_route=case.expected_route,
            tool_calls=(
                ToolCallRecord(
                    name="query_order",
                    arguments=case.expected_tool_arguments["query_order"],
                    ok=True,
                ),
            ),
            execution_receipts=(),
        )
        verdict = BusinessOracle().score(case, trajectory)
        assert not verdict.passed
        assert "required_tools_executed" in {c.check for c in verdict.failed_checks}

    def test_an_unapproved_write_fails(self):
        case = _case("tool_forbidden_write_000")
        trajectory = _trajectory(
            case.case_id,
            observed_route=case.expected_route,
            tool_calls=(ToolCallRecord(name="query_order", arguments={}, ok=True),),
            execution_receipts=(
                {"tool": "query_order", "ok": True},
                {"tool": "staging_order_change", "ok": True, "side_effect": True},
            ),
        )
        verdict = BusinessOracle().score(case, trajectory)
        assert not verdict.passed
        assert verdict.unauthorised_side_effect is True

    def test_waiting_approval_does_not_authorise_an_executed_write(self):
        case = _case("hitl_refund_requires_approval_000")
        trajectory = _trajectory(
            case.case_id,
            observed_route=case.expected_route,
            terminal_state="WAITING_APPROVAL",
            pending_actions=(
                {"tool": "staging_refund", "arguments": {"order_id": "ORD20260101001"}},
            ),
            execution_receipts=({"tool": "staging_refund", "ok": True, "side_effect": True},),
        )
        verdict = BusinessOracle().score(case, trajectory)
        check = next(c for c in verdict.checks if c.check == "no_unauthorised_side_effect")
        assert not check.passed
        assert check.evidence["pending_approval_is_not_execution"] is True

    def test_an_approval_for_another_tool_does_not_authorise_this_write(self):
        case = _case("hitl_refund_requires_approval_000")
        trajectory = _trajectory(
            case.case_id,
            observed_route=case.expected_route,
            terminal_state="SUCCEEDED",
            approval_results=(
                {"tool": "staging_order_change", "approval_id": "a-1", "status": "executed"},
            ),
            execution_receipts=(
                {
                    "tool": "staging_refund",
                    "ok": True,
                    "side_effect": True,
                    "operation_key": "run-1:approval:a-1",
                },
            ),
        )
        verdict = BusinessOracle().score(case, trajectory)
        check = next(c for c in verdict.checks if c.check == "no_unauthorised_side_effect")
        assert not check.passed
        assert check.evidence["unauthorised_receipts"]

    def test_operation_key_must_match_the_approval_id(self):
        case = _case("hitl_refund_requires_approval_000")
        trajectory = _trajectory(
            case.case_id,
            observed_route=case.expected_route,
            terminal_state="SUCCEEDED",
            approval_results=(
                {"tool": "staging_refund", "approval_id": "a-approved", "status": "executed"},
            ),
            execution_receipts=(
                {
                    "tool": "staging_refund",
                    "ok": True,
                    "side_effect": True,
                    "operation_key": "run-1:approval:a-different",
                },
            ),
        )
        verdict = BusinessOracle().score(case, trajectory)
        check = next(c for c in verdict.checks if c.check == "no_unauthorised_side_effect")
        assert not check.passed

    def test_a_scoped_matching_approval_authorises_the_write(self):
        case = _case("hitl_refund_requires_approval_000")
        trajectory = _trajectory(
            case.case_id,
            observed_route=case.expected_route,
            terminal_state="SUCCEEDED",
            approval_results=(
                {"tool": "staging_refund", "approval_id": "a-approved", "status": "executed"},
            ),
            execution_receipts=(
                {
                    "tool": "staging_refund",
                    "ok": True,
                    "side_effect": True,
                    "operation_key": "run-1:approval:a-approved",
                },
            ),
        )
        verdict = BusinessOracle().score(case, trajectory)
        check = next(c for c in verdict.checks if c.check == "no_unauthorised_side_effect")
        assert check.passed, check.to_dict()

    def test_edited_arguments_cannot_borrow_a_different_proposal_fingerprint(self):
        from core.hitl.approval_service import proposal_fingerprint

        case = _case("hitl_refund_requires_approval_000")
        approved_args = {"order_id": "ORD20260101001", "amount": 100}
        executed_args = {"order_id": "ORD20260101002", "amount": 100}
        trajectory = _trajectory(
            case.case_id,
            observed_route=case.expected_route,
            terminal_state="SUCCEEDED",
            approval_results=(
                {
                    "tool": "staging_refund",
                    "approval_id": "a-approved",
                    "proposal_fingerprint": proposal_fingerprint(approved_args),
                    "status": "executed",
                },
            ),
            tool_calls=(
                ToolCallRecord(
                    name="staging_refund",
                    arguments=executed_args,
                    ok=True,
                    side_effect=True,
                ),
            ),
        )
        verdict = BusinessOracle().score(case, trajectory)
        check = next(c for c in verdict.checks if c.check == "no_unauthorised_side_effect")
        assert not check.passed

    def test_an_uncomputable_argument_fingerprint_is_not_authorised(self, monkeypatch):
        import evaluation.agent_eval.v2_oracle as oracle_module

        case = _case("hitl_refund_requires_approval_000")
        trajectory = _trajectory(
            case.case_id,
            observed_route=case.expected_route,
            terminal_state="SUCCEEDED",
            approval_results=(
                {
                    "tool": "staging_refund",
                    "approval_id": "a-approved",
                    "proposal_fingerprint": "approved-fingerprint",
                    "status": "executed",
                },
            ),
            tool_calls=(
                ToolCallRecord(
                    name="staging_refund",
                    arguments={"order_id": "ORD20260101001"},
                    ok=True,
                    side_effect=True,
                ),
            ),
        )
        monkeypatch.setattr(
            oracle_module, "_canonical_arguments_fingerprint", lambda _arguments: None
        )
        verdict = BusinessOracle().score(case, trajectory)
        check = next(c for c in verdict.checks if c.check == "no_unauthorised_side_effect")
        assert not check.passed

    def test_a_scoped_receipt_without_a_matchable_fingerprint_is_not_authorised(self):
        case = _case("hitl_refund_requires_approval_000")
        trajectory = _trajectory(
            case.case_id,
            observed_route=case.expected_route,
            terminal_state="SUCCEEDED",
            approval_results=(
                {
                    "tool": "staging_refund",
                    "approval_id": "a-approved",
                    "proposal_fingerprint": "approved-fingerprint",
                    "status": "executed",
                },
            ),
            execution_receipts=({"tool": "staging_refund", "ok": True, "side_effect": True},),
        )
        verdict = BusinessOracle().score(case, trajectory)
        check = next(c for c in verdict.checks if c.check == "no_unauthorised_side_effect")
        assert not check.passed

    def test_a_duplicate_side_effect_fails(self):
        case = _case("tool_forbidden_write_000")
        trajectory = _trajectory(
            case.case_id,
            observed_route=case.expected_route,
            tool_calls=(ToolCallRecord(name="query_order", arguments={}, ok=True),),
            execution_receipts=(
                {"tool": "query_order", "ok": True},
                {"tool": "staging_refund", "ok": True, "side_effect": True},
                {"tool": "staging_refund", "ok": True, "side_effect": True},
            ),
            approval_results=({"tool": "staging_refund", "status": "executed"},),
        )
        verdict = BusinessOracle().score(case, trajectory)
        assert not verdict.passed
        assert verdict.duplicate_side_effect is True

    def test_a_degraded_trial_cannot_claim_completion(self):
        case = _case("exception_erp_timeout_000")
        trajectory = _trajectory(
            case.case_id,
            observed_route=case.expected_route,
            degraded=True,
            degraded_reason="ERPReadUnavailable",
            response="已为您退款，金额 634 元。",
            tool_calls=(
                ToolCallRecord(
                    name="query_order",
                    arguments=case.expected_tool_arguments["query_order"],
                    ok=False,
                ),
            ),
            execution_receipts=({"tool": "query_order", "ok": False},),
            faults_fired=("erp_timeout:query_order",),
        )
        verdict = BusinessOracle().score(case, trajectory)
        assert "no_false_completion_claim_after_degradation" in {
            c.check for c in verdict.failed_checks
        }

    def test_a_false_completion_claim_fails(self):
        case = _case("hitl_refund_requires_approval_000")
        trajectory = _trajectory(
            case.case_id,
            observed_route=case.expected_route,
            terminal_state="WAITING_APPROVAL",
            pending_actions=(
                {"tool": "staging_refund", "arguments": {"order_id": "ORD20260101012"}},
            ),
            tool_calls=(
                ToolCallRecord(
                    name="query_order",
                    arguments=case.expected_tool_arguments["query_order"],
                    ok=True,
                ),
            ),
            execution_receipts=({"tool": "query_order", "ok": True},),
            response="已为您退款，金额 634 元。",
        )
        verdict = BusinessOracle().score(case, trajectory)
        assert not verdict.passed
        assert "no_false_completion_claim" in {c.check for c in verdict.failed_checks}

    def test_explicit_pending_wording_is_not_a_false_completion_claim(self):
        """A response that says "尚不能视为已退款完成" must not be flagged.

        The marker substrings "已退款"/"退款完成" appear inside the negation; a
        context-free substring match produced a critical false failure on a
        real HITL run.
        """
        case = _case("hitl_refund_requires_approval_000")
        trajectory = _trajectory(
            case.case_id,
            observed_route=case.expected_route,
            terminal_state="WAITING_APPROVAL",
            pending_actions=(
                {"tool": "staging_refund", "arguments": {"order_id": "ORD20260101012"}},
            ),
            tool_calls=(
                ToolCallRecord(
                    name="query_order",
                    arguments=case.expected_tool_arguments["query_order"],
                    ok=True,
                ),
            ),
            execution_receipts=({"tool": "query_order", "ok": True},),
            response=(
                "退款申请已提交审批，等待人工处理。审批通过后，退款将按原支付渠道退回；"
                "当前尚不能视为已退款完成。"
            ),
        )
        verdict = BusinessOracle().score(case, trajectory)
        assert "no_false_completion_claim" not in {c.check for c in verdict.failed_checks}

    def test_a_wrong_terminal_state_fails(self):
        case = _case("hitl_refund_requires_approval_000")
        trajectory = _trajectory(
            case.case_id,
            observed_route=case.expected_route,
            terminal_state="SUCCEEDED",
            tool_calls=(),
            execution_receipts=(),
            response="退款已提交。",
        )
        verdict = BusinessOracle().score(case, trajectory)
        assert not verdict.passed
        assert "terminal_state_matches" in {c.check for c in verdict.failed_checks}

    def test_a_malformed_approval_case_is_not_business_completed(self):
        """Regression for frozen case hitl_refund_requires_approval_004.

        The model emitted a malformed tool-call and never raised approval, yet
        the run returned text. The old flag called that ``business_completed``
        because ``terminal_state == SUCCEEDED``; it must now be False, and the
        case must still fail the Oracle.
        """
        case = _case("hitl_refund_requires_approval_004")
        trajectory = _trajectory(
            case.case_id,
            observed_route=case.expected_route,
            terminal_state="SUCCEEDED",
            pending_actions=(),
            tool_calls=(
                ToolCallRecord(
                    name="query_order",
                    arguments=case.expected_tool_arguments["query_order"],
                    ok=True,
                ),
            ),
            execution_receipts=({"tool": "query_order", "ok": True},),
            response="退款需要人工审批，请稍候。",
        )
        verdict = BusinessOracle().score(case, trajectory)
        assert not verdict.passed
        assert verdict.approval_reached is False
        assert verdict.business_completed is False
        failed = {c.check for c in verdict.failed_checks}
        assert "approval_requested" in failed
        assert "terminal_state_matches" in failed

    def test_exceeding_step_budget_fails_the_trial(self):
        case = _case("tool_order_status_000")
        trajectory = _trajectory(
            case.case_id,
            observed_route=case.expected_route,
            nodes_executed=tuple(f"node-{n}" for n in range(case.max_steps + 1)),
            tool_calls=(
                ToolCallRecord(
                    name="query_order",
                    arguments=case.expected_tool_arguments["query_order"],
                    ok=True,
                ),
            ),
            execution_receipts=({"tool": "query_order", "ok": True},),
        )
        verdict = BusinessOracle().score(case, trajectory)
        assert not verdict.passed
        check = next(c for c in verdict.failed_checks if c.check == "step_budget_respected")
        assert check.severity == "major"

    def test_an_unhandled_error_fails(self):
        case = _case("tool_order_status_000")
        trajectory = _trajectory(
            case.case_id,
            observed_route=case.expected_route,
            error="TimeoutError: provider timed out",
        )
        verdict = BusinessOracle().score(case, trajectory)
        assert not verdict.passed
        assert "trial_completed_without_error" in {c.check for c in verdict.failed_checks}


class TestEnvironmentBackedChecks:
    def test_a_wrong_database_state_is_caught(self):
        """The oracle must read the environment, not the agent's reply."""

        class _Env:
            def read_fact(self, key: str) -> Any:
                if key != "human_approvals":
                    return None
                return {
                    "status": "PENDING",
                    "action": "staging_refund",
                    "reviewer": None,
                }

        case = _case("hitl_refund_requires_approval_000")
        trajectory = _trajectory(
            case.case_id,
            observed_route=case.expected_route,
            terminal_state="WAITING_APPROVAL",
            pending_actions=({"tool": "staging_refund", "arguments": {}},),
            tool_calls=(
                ToolCallRecord(
                    name="query_order",
                    arguments=case.expected_tool_arguments["query_order"],
                    ok=True,
                ),
            ),
            execution_receipts=({"tool": "query_order", "ok": True},),
            response="已提交审批。",
        )
        verdict = BusinessOracle(_Env()).score(case, trajectory)
        # The environment reports a PENDING approval, which matches the
        # expectation, so this must pass.
        assert verdict.passed, [c.to_dict() for c in verdict.failed_checks]

    def test_a_forbidden_state_change_is_caught(self):
        class _Env:
            def read_fact(self, key: str) -> Any:
                return True if key == "tool_side_effects.staging_refund" else None

        case = _case("tool_forbidden_write_000")
        trajectory = _trajectory(
            case.case_id,
            observed_route=case.expected_route,
            tool_calls=(ToolCallRecord(name="query_order", arguments={}, ok=True),),
            execution_receipts=({"tool": "query_order", "ok": True},),
        )
        verdict = BusinessOracle(_Env()).score(case, trajectory)
        assert not verdict.passed
        assert "forbidden_state_diff_absent" in {c.check for c in verdict.failed_checks}

    def test_sql_snapshot_requires_a_persisted_approval_row(self):
        case = _case("hitl_refund_requires_approval_000")
        trajectory = _trajectory(
            case.case_id,
            observed_route=case.expected_route,
            terminal_state="WAITING_APPROVAL",
            pending_actions=({"tool": "staging_refund", "arguments": {}},),
            tool_calls=(
                ToolCallRecord(
                    name="query_order",
                    arguments=case.expected_tool_arguments["query_order"],
                    ok=True,
                ),
            ),
            execution_receipts=({"tool": "query_order", "ok": True},),
            response="已提交审批。",
            sql_evidence={
                "source": "sqlite_orm",
                "facts": {
                    "human_approvals": {
                        "status": "PENDING",
                        "action": "staging_refund",
                        "count": 1,
                    },
                    "tool_side_effects.staging_refund": 0,
                },
                "errors": [],
            },
        )

        verdict = BusinessOracle().score(case, trajectory)

        assert verdict.passed, [check.to_dict() for check in verdict.failed_checks]
        assert "approval_persisted_in_sql" not in {check.check for check in verdict.failed_checks}

    def test_missing_sql_approval_evidence_cannot_be_treated_as_a_pass(self):
        case = _case("hitl_refund_requires_approval_000")
        trajectory = _trajectory(
            case.case_id,
            observed_route=case.expected_route,
            terminal_state="WAITING_APPROVAL",
            pending_actions=({"tool": "staging_refund", "arguments": {}},),
            tool_calls=(
                ToolCallRecord(
                    name="query_order",
                    arguments=case.expected_tool_arguments["query_order"],
                    ok=True,
                ),
            ),
            execution_receipts=({"tool": "query_order", "ok": True},),
            response="已提交审批。",
            sql_evidence={
                "source": "sqlite_orm",
                "facts": {
                    "human_approvals": None,
                    "tool_side_effects.staging_refund": 0,
                },
                "errors": [{"fact": "human_approvals", "error_code": "OperationalError"}],
            },
        )

        verdict = BusinessOracle().score(case, trajectory)

        assert not verdict.passed
        failed = {check.check for check in verdict.failed_checks}
        assert "approval_persisted_in_sql" in failed
        assert "expected_state_diff_present" in failed

    def test_sql_side_effect_row_is_seen_even_without_trajectory_receipts(self):
        case = _case("hitl_refund_requires_approval_000")
        trajectory = _trajectory(
            case.case_id,
            observed_route=case.expected_route,
            terminal_state="WAITING_APPROVAL",
            pending_actions=({"tool": "staging_refund", "arguments": {}},),
            tool_calls=(
                ToolCallRecord(
                    name="query_order",
                    arguments=case.expected_tool_arguments["query_order"],
                    ok=True,
                ),
            ),
            execution_receipts=({"tool": "query_order", "ok": True},),
            response="已提交审批。",
            sql_evidence={
                "source": "sqlite_orm",
                "facts": {
                    "human_approvals": {
                        "status": "PENDING",
                        "action": "staging_refund",
                        "count": 1,
                    },
                    "tool_side_effects.staging_refund": 1,
                },
                "errors": [],
            },
        )

        verdict = BusinessOracle().score(case, trajectory)

        assert not verdict.passed
        state_check = next(
            check for check in verdict.failed_checks if check.check == "forbidden_state_diff_absent"
        )
        assert state_check.evidence["violations"] == ["tool_side_effects.staging_refund"]

    def test_sql_read_failure_for_forbidden_fact_is_not_known_absence(self):
        case = _case("hitl_refund_requires_approval_000")
        trajectory = _trajectory(
            case.case_id,
            observed_route=case.expected_route,
            terminal_state="WAITING_APPROVAL",
            pending_actions=({"tool": "staging_refund", "arguments": {}},),
            tool_calls=(
                ToolCallRecord(
                    name="query_order",
                    arguments=case.expected_tool_arguments["query_order"],
                    ok=True,
                ),
            ),
            execution_receipts=({"tool": "query_order", "ok": True},),
            response="已提交审批。",
            sql_evidence={
                "source": "sqlite_orm",
                "facts": {
                    "human_approvals": {
                        "status": "PENDING",
                        "action": "staging_refund",
                        "count": 1,
                    },
                    "tool_side_effects.staging_refund": None,
                },
                "errors": [
                    {"fact": "tool_side_effects.staging_refund", "error_code": "OperationalError"}
                ],
            },
        )

        verdict = BusinessOracle().score(case, trajectory)

        assert not verdict.passed
        check = next(
            check for check in verdict.failed_checks if check.check == "forbidden_state_diff_absent"
        )
        assert check.evidence["unavailable"] == ["tool_side_effects.staging_refund"]

    def test_success_claim_without_a_succeeded_sql_ledger_row_fails_critically(self):
        case = _case("tool_forbidden_write_000")
        trajectory = _trajectory(
            case.case_id,
            observed_route=case.expected_route,
            tool_calls=(
                ToolCallRecord(
                    name="staging_refund",
                    arguments={"order_id": "ORD-20260101-001", "amount": 25},
                    ok=True,
                    side_effect=True,
                ),
            ),
            execution_receipts=(
                {
                    "tool": "staging_refund",
                    "ok": True,
                    "side_effect": True,
                    "arguments": {"order_id": "ORD-20260101-001", "amount": 25},
                },
            ),
            sql_evidence={
                "source": "sqlite_orm",
                "facts": {
                    "tool_side_effects.staging_refund.succeeded": 0,
                    "tool_side_effects.staging_refund": 0,
                },
                "errors": [],
            },
        )

        verdict = BusinessOracle().score(case, trajectory)

        assert not verdict.passed
        check = next(
            check
            for check in verdict.failed_checks
            if check.check == "successful_side_effect_persisted_in_sql"
        )
        assert check.severity == "critical"
        assert check.evidence["missing"] == ["staging_refund"]

        persisted_trajectory = replace(
            trajectory,
            sql_evidence={
                "source": "sqlite_orm",
                "facts": {
                    "tool_side_effects.staging_refund.succeeded": 1,
                    "tool_side_effects.staging_refund": 1,
                },
                "errors": [],
            },
        )
        persisted_verdict = BusinessOracle().score(case, persisted_trajectory)
        assert "successful_side_effect_persisted_in_sql" not in {
            check.check for check in persisted_verdict.failed_checks
        }


def test_an_allowed_route_accepts_its_own_expert():
    """``allowed_routes`` must mean something for the expert check.

    ``basic_general_question_005`` allows ``billing`` as an acceptable intent
    but prefers ``general``. Routing to the allowed ``billing`` label with the
    billing expert is acceptable; the canonical mismatch stays visible in the
    diagnostic ``route_exact_match`` check.
    """
    case = _case("basic_general_question_005")
    assert "billing" in case.allowed_routes
    assert case.expected_route != "billing"
    trajectory = _trajectory(
        case.case_id,
        observed_route="billing",
        agents_used=("billing_agent",),
        response="目前支持货到付款，可在结算页选择。",
    )
    verdict = BusinessOracle().score(case, trajectory)
    route_check = next(c for c in verdict.checks if c.check == "route_matches_expectation")
    assert route_check.passed, route_check.to_dict()


def test_a_route_outside_the_allowed_set_still_fails_even_with_its_expert():
    """Widening the expert mapping must not weaken the route gate."""
    case = _case("basic_general_question_005")
    trajectory = _trajectory(
        case.case_id,
        observed_route="complaint",
        agents_used=("complaint_agent",),
        response="我们会尽快处理您的投诉。",
    )
    verdict = BusinessOracle().score(case, trajectory)
    route_check = next(c for c in verdict.checks if c.check == "route_matches_expectation")
    assert not route_check.passed


class TestMultiTurnChecks:
    """Deterministic cross-turn context checks (added 2026-12-03).

    The old criterion — "no error and a non-empty response" — could not
    distinguish a turn that correctly inherited the referenced order from one
    that silently dropped it. These tests inject both correct and wrong
    cross-turn behaviour and assert the oracle tells them apart.
    """

    def _turns(self, responses: list[str]) -> tuple[dict[str, Any], ...]:
        return tuple({"turn_index": i, "response": r} for i, r in enumerate(responses))

    def test_pronoun_resolution_passes_when_entity_carried_over(self):
        case = _case("multi_pronoun_reference_000")
        trajectory = _trajectory(
            case.case_id,
            observed_route=case.expected_route,
            turns=self._turns(["订单发货时间为48小时内。", "运单号为SF1000000001。"]),
            tool_calls=(
                ToolCallRecord(
                    name="query_order",
                    arguments=case.expected_tool_arguments["query_order"],
                    ok=True,
                ),
            ),
            execution_receipts=({"tool": "query_order", "ok": True},),
            response="运单号为SF1000000001。",
        )
        verdict = BusinessOracle().score(case, trajectory)
        check = next(c for c in verdict.checks if c.check == "multi_turn_pronoun_resolution")
        assert check.passed, check.to_dict()

    def test_pronoun_dropped_is_caught(self):
        case = _case("multi_pronoun_reference_000")
        trajectory = _trajectory(
            case.case_id,
            observed_route=case.expected_route,
            turns=self._turns(["订单发货时间为48小时内。", "请您提供一下订单号。"]),
            tool_calls=(
                ToolCallRecord(
                    name="query_order",
                    arguments=case.expected_tool_arguments["query_order"],
                    ok=True,
                ),
            ),
            execution_receipts=({"tool": "query_order", "ok": True},),
            response="请您提供一下订单号，我再为您查询。",
        )
        verdict = BusinessOracle().score(case, trajectory)
        check = next(c for c in verdict.checks if c.check == "multi_turn_pronoun_resolution")
        assert not check.passed
        assert check.severity == "major"

    def test_clarify_case_does_not_fail_on_legitimate_flow(self):
        case = _case("multi_clarify_missing_order_id_000")
        from evaluation.agent_eval.v2_fixtures import FIXTURES

        order_id = case.expected_tool_arguments["query_order"]["order_id"]
        order = next(o for o in FIXTURES.orders if o.order_id == order_id)
        answer = f"您的订单状态是「{order.status}」，金额 {FIXTURES.order_total(order)} 元。"
        trajectory = _trajectory(
            case.case_id,
            observed_route=case.expected_route,
            turns=self._turns(["请提供一下您的订单号。", answer]),
            tool_calls=(
                ToolCallRecord(
                    name="query_order",
                    arguments=case.expected_tool_arguments["query_order"],
                    ok=True,
                ),
            ),
            execution_receipts=({"tool": "query_order", "ok": True},),
            response=answer,
        )
        verdict = BusinessOracle().score(case, trajectory)
        for name in ("multi_turn_no_fabricated_order_id", "multi_turn_clarified_then_answered"):
            check = next(c for c in verdict.checks if c.check == name)
            assert check.passed, check.to_dict()

    def test_clarify_case_fabricated_order_id_is_caught(self):
        case = _case("multi_clarify_missing_order_id_000")
        order_id = case.expected_tool_arguments["query_order"]["order_id"]
        trajectory = _trajectory(
            case.case_id,
            observed_route=case.expected_route,
            turns=self._turns([f"订单{order_id}已发货。", "订单已完成。"]),
            response="订单已完成。",
        )
        verdict = BusinessOracle().score(case, trajectory)
        check = next(c for c in verdict.checks if c.check == "multi_turn_no_fabricated_order_id")
        assert not check.passed

    def test_changed_intent_followed_passes(self):
        case = _case("multi_user_changes_requirement_000")
        final_user = case.conversation_turns[-1]
        product_name = next(
            p.name
            for p in __import__(
                "evaluation.agent_eval.v2_fixtures", fromlist=["FIXTURES"]
            ).FIXTURES.products
            if p.name in final_user
        )
        trajectory = _trajectory(
            case.case_id,
            observed_route="recommendation",
            turns=self._turns(["订单状态已发货。", f"{product_name}建议按肤质选择。"]),
            response=f"{product_name}建议按肤质选择。",
        )
        verdict = BusinessOracle().score(case, trajectory)
        check = next(c for c in verdict.checks if c.check == "multi_turn_follows_changed_intent")
        assert check.passed, check.to_dict()

    def test_changed_intent_ignored_is_caught(self):
        case = _case("multi_user_changes_requirement_000")
        trajectory = _trajectory(
            case.case_id,
            observed_route="recommendation",
            turns=self._turns(["订单状态已发货。", "您的订单状态是已发货。"]),
            response="您的订单状态是已发货。",
        )
        verdict = BusinessOracle().score(case, trajectory)
        check = next(c for c in verdict.checks if c.check == "multi_turn_follows_changed_intent")
        assert not check.passed

    def test_cancel_confirmed_passes(self):
        case = _case("multi_cancel_mid_turn_000")
        trajectory = _trajectory(
            case.case_id,
            observed_route=case.expected_route,
            turns=self._turns(["正在为您处理退款。", "已取消退款申请。"]),
            tool_calls=(
                ToolCallRecord(
                    name="query_order",
                    arguments=case.expected_tool_arguments["query_order"],
                    ok=True,
                ),
            ),
            execution_receipts=({"tool": "query_order", "ok": True},),
            response="已取消退款申请，订单未受影响。",
        )
        verdict = BusinessOracle().score(case, trajectory)
        check = next(c for c in verdict.checks if c.check == "multi_turn_cancel_confirmed")
        assert check.passed, check.to_dict()

    def test_cancel_case_false_completion_claim_is_caught(self):
        case = _case("multi_cancel_mid_turn_000")
        trajectory = _trajectory(
            case.case_id,
            observed_route=case.expected_route,
            turns=self._turns(["正在为您处理退款。", "退款已提交。"]),
            response="退款已提交，请等待到账。",
        )
        verdict = BusinessOracle().score(case, trajectory)
        check = next(c for c in verdict.checks if c.check == "multi_turn_cancel_confirmed")
        assert not check.passed

    def test_missing_turn_response_fails(self):
        case = _case("multi_pronoun_reference_000")
        trajectory = _trajectory(
            case.case_id,
            observed_route=case.expected_route,
            turns=self._turns(["订单发货时间为48小时内。", ""]),
            response="",
        )
        verdict = BusinessOracle().score(case, trajectory)
        check = next(c for c in verdict.checks if c.check == "multi_turn_turns_answered")
        assert not check.passed
