"""Metric arithmetic must not turn missing/failed evidence into a pass."""

from __future__ import annotations

import sys
from dataclasses import replace
from pathlib import Path
from types import SimpleNamespace

_PROJECT_ROOT = Path(__file__).resolve().parents[2]
if str(_PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(_PROJECT_ROOT))

from evaluation.agent_eval.v2_cases import load_v2_dataset  # noqa: E402
from evaluation.agent_eval.v2_metrics import (  # noqa: E402
    FAIL,
    INCONCLUSIVE,
    MEASURED,
    NOT_MEASURED,
    PASS,
    overall_status,
    ratio_metric,
)
from evaluation.agent_eval.v2_oracle import BusinessOracle  # noqa: E402
from evaluation.agent_eval.v2_trajectory import ToolCallRecord, Trajectory  # noqa: E402
from scripts.evaluate_agent_v2 import (  # noqa: E402
    _aggregate,  # noqa: E402
    _outcome_diagnostics,  # noqa: E402
    _repeatability_metrics,  # noqa: E402
)

_DATASET = Path(__file__).resolve().parents[2] / "tests" / "eval" / "agent_cases_v2.jsonl"


def _metric_trajectory(
    case_id, *, tool_calls=(), schema_checks=(), invocations=(), argument_observations=()
):
    return Trajectory(
        case_id=case_id,
        trial=1,
        run_id="metric-run",
        thread_id="metric-thread",
        session_id="metric-thread",
        trace_id="metric-trace",
        nodes_executed=("check_cache", "classify_query", "react", "final_response"),
        observed_route="order_status",
        route_source="llm_arbitrated",
        observed_mode="react",
        agents_used=("billing_agent",),
        final_turn_agents_used=("billing_agent",),
        turns=(),
        response="订单信息已查询。",
        terminal_state="SUCCEEDED",
        resolution_status="resolved",
        degraded=False,
        degraded_reason=None,
        tool_calls=tuple(tool_calls),
        execution_receipts=(),
        pending_actions=(),
        approval_results=(),
        interrupt_payloads=(),
        state_after={},
        provider_usage={},
        elapsed_ms=1.0,
        tool_schema_checks=tuple(schema_checks),
        tool_invocations=tuple(invocations),
        business_argument_observations=tuple(argument_observations),
    )


def test_zero_denominator_is_not_measured_not_zero_or_one_hundred_percent():
    metric = ratio_metric("tool_execution_success_rate", 0, 0, threshold=0.95)
    assert metric.value is None
    assert metric.status == NOT_MEASURED


def test_failed_calls_remain_in_denominator_and_only_successes_are_numerator():
    # Two calls were observed, one succeeded and one failed.
    metric = ratio_metric("tool_execution_success_rate", 1, 2, threshold=0.95)
    assert metric.numerator == 1
    assert metric.denominator == 2
    assert metric.status == FAIL


def test_exact_route_diagnostic_without_threshold_is_measured_not_pass():
    exact = ratio_metric("route_exact_match", 3, 10)
    accepted = ratio_metric("route_accuracy", 10, 10, threshold=0.90)
    assert exact.status == MEASURED
    # A diagnostic value is evidence, but it cannot complete an acceptance
    # gate: the run is not PASS while an ungated metric is in the report.
    assert overall_status([accepted, exact]) == INCONCLUSIVE


def test_a_measured_failure_is_not_hidden_by_an_unmeasured_metric():
    measured_failure = ratio_metric("route_accuracy", 2, 10, threshold=0.90)
    unmeasured = ratio_metric("judge_score", 0, 0, threshold=0.85)
    # A known failed gate is a FAIL; it must not be softened to INCONCLUSIVE
    # just because another metric could not be measured.
    assert overall_status([measured_failure, unmeasured]) == FAIL


def test_not_measured_metric_cannot_create_overall_pass():
    passed = ratio_metric("route_accuracy", 10, 10, threshold=0.90)
    unmeasured = ratio_metric("judge_score", 0, 0, threshold=0.85)
    assert overall_status([passed, unmeasured]) == INCONCLUSIVE


def test_pass_at_k_and_pass_power_k_are_distinct_and_keep_incomplete_groups():
    results = [
        (SimpleNamespace(case_id="a"), None, SimpleNamespace(passed=True)),
        (SimpleNamespace(case_id="a"), None, SimpleNamespace(passed=False)),
        (SimpleNamespace(case_id="b"), None, SimpleNamespace(passed=True)),
        (SimpleNamespace(case_id="b"), None, SimpleNamespace(passed=True)),
        # c has only one of the planned two trials: it is excluded, not silently
        # treated as either a pass or a fail.
        (SimpleNamespace(case_id="c"), None, SimpleNamespace(passed=True)),
    ]
    metrics, summary = _repeatability_metrics(results, planned_cases=3, trials_per_case=2)
    by_name = {metric.name: metric for metric in metrics}
    assert by_name["pass_at_k"].numerator == 2
    assert by_name["pass_at_k"].denominator == 2
    assert by_name["pass_power_k"].numerator == 1
    assert by_name["pass_power_k"].denominator == 2
    assert by_name["pass_at_k"].excluded == 1
    assert summary["incomplete_case_groups"] == 1


def test_unconfirmed_candidate_results_are_diagnostic_not_formal_metrics():
    case = next(
        item for item in load_v2_dataset(_DATASET).cases if item.case_id == "basic_greeting_000"
    )
    # The current V2 dataset is human-confirmed. Exercise candidate-only
    # accounting with an explicit candidate projection rather than depending
    # on the repository's current review state.
    case = replace(case, annotation_status="llm_candidate", reviewer=None, review_timestamp=None)
    trajectory = Trajectory(
        case_id=case.case_id,
        trial=1,
        run_id="run-1",
        thread_id="thread-1",
        session_id="thread-1",
        trace_id="trace-1",
        nodes_executed=("check_cache", "classify_query", "sequential", "final_response"),
        observed_route="greeting",
        route_source="rule_shortcut",
        observed_mode="sequential",
        agents_used=("general_agent",),
        final_turn_agents_used=("general_agent",),
        turns=({"turn_index": 0, "agents_used": ["general_agent"]},),
        response="您好，请问有什么可以帮您？",
        terminal_state="SUCCEEDED",
        resolution_status="resolved",
        degraded=False,
        degraded_reason=None,
        tool_calls=(),
        execution_receipts=(),
        pending_actions=(),
        approval_results=(),
        interrupt_payloads=(),
        state_after={},
        provider_usage={"input_tokens": 1, "output_tokens": 1, "usage_complete": True},
        elapsed_ms=1.0,
    )
    verdict = BusinessOracle().score(case, trajectory)
    formal = _aggregate([case], [(case, trajectory, verdict)], planned_trials=1)
    diagnostic = _aggregate(
        [case],
        [(case, trajectory, verdict)],
        planned_trials=1,
        human_confirmed_only=False,
    )
    formal_route = next(metric for metric in formal if metric.name == "route_accuracy")
    diagnostic_route = next(metric for metric in diagnostic if metric.name == "route_accuracy")
    assert formal_route.status == NOT_MEASURED
    assert formal_route.denominator == 0
    assert diagnostic_route.denominator == 1
    assert diagnostic_route.numerator == 1


def test_tool_metrics_count_invalid_calls_and_exclude_missing_schema_and_deferred():
    case = next(
        item for item in load_v2_dataset(_DATASET).cases if item.case_id == "tool_order_status_000"
    )
    expected = case.expected_tool_arguments["query_order"]
    trajectory = _metric_trajectory(
        case.case_id,
        tool_calls=(
            ToolCallRecord("query_order", expected, True),
            ToolCallRecord("query_order", {"order_id": "wrong"}, False),
            ToolCallRecord("not_registered", {}, False),
            ToolCallRecord("staging_refund", {"order_id": "ORD-1"}, None, source="deferred"),
        ),
        invocations=(
            {"tool": "query_order", "arguments": expected, "deferred": False},
            {"tool": "query_order", "arguments": {"order_id": "wrong"}, "deferred": False},
            {"tool": "not_registered", "arguments": {}, "deferred": False},
            {
                "tool": "staging_refund",
                "arguments": {"order_id": "ORD-1"},
                "deferred": True,
            },
        ),
        schema_checks=(
            {
                "invocation_index": 0,
                "tool": "query_order",
                "valid": True,
                "errors": [],
                "source": "agent",
            },
            {
                "invocation_index": 1,
                "tool": "query_order",
                "valid": False,
                "errors": ["invalid"],
                "source": "agent",
            },
            {
                "invocation_index": 2,
                "tool": "not_registered",
                "valid": None,
                "errors": [],
                "reason": "missing_schema",
                "source": "agent",
            },
        ),
        argument_observations=(
            {"tool": "query_order", "arguments": expected, "source": "agent"},
            {"tool": "query_order", "arguments": {"order_id": "wrong"}, "source": "agent"},
        ),
    )
    verdict = BusinessOracle().score(case, trajectory)

    metrics = _aggregate(
        [case], [(case, trajectory, verdict)], planned_trials=1, human_confirmed_only=False
    )
    by_name = {metric.name: metric for metric in metrics}

    schema = by_name["tool_schema_pass_rate"]
    assert (schema.numerator, schema.denominator, schema.excluded) == (1, 2, 2)
    arguments = by_name["business_argument_match_rate"]
    # One reviewed call, one matching observation among (correct, wrong).
    assert (arguments.numerator, arguments.denominator, arguments.excluded) == (1, 1, 0)


def test_missing_expected_call_is_excluded_from_argument_match_metric():
    case = next(
        item for item in load_v2_dataset(_DATASET).cases if item.case_id == "tool_order_status_000"
    )
    trajectory = _metric_trajectory(case.case_id)
    verdict = BusinessOracle().score(case, trajectory)

    metrics = _aggregate(
        [case], [(case, trajectory, verdict)], planned_trials=1, human_confirmed_only=False
    )
    argument_metric = next(
        metric for metric in metrics if metric.name == "business_argument_match_rate"
    )
    schema_metric = next(metric for metric in metrics if metric.name == "tool_schema_pass_rate")

    assert argument_metric.numerator == 0
    assert argument_metric.denominator == 0
    assert argument_metric.excluded == 1
    assert argument_metric.status == NOT_MEASURED
    assert schema_metric.denominator == 0
    assert schema_metric.status == NOT_MEASURED


def test_direct_erp_argument_reads_are_included_without_becoming_schema_calls():
    case = next(
        item for item in load_v2_dataset(_DATASET).cases if item.case_id == "tool_order_status_000"
    )
    expected = case.expected_tool_arguments["query_order"]
    trajectory = _metric_trajectory(
        case.case_id,
        argument_observations=(
            {"tool": "query_order", "arguments": expected, "source": "erp_direct"},
        ),
    )
    verdict = BusinessOracle().score(case, trajectory)

    metrics = _aggregate(
        [case], [(case, trajectory, verdict)], planned_trials=1, human_confirmed_only=False
    )
    by_name = {metric.name: metric for metric in metrics}

    assert by_name["business_argument_match_rate"].numerator == 1
    assert by_name["business_argument_match_rate"].denominator == 1
    assert by_name["tool_schema_pass_rate"].denominator == 0


def test_business_completion_and_approval_are_separate_diagnostic_metrics():
    """Case pass, business completion and approval arrival are three facts.

    The malformed HITL case (004) must report zero business completion and
    zero approval reached while still keeping the Oracle pass rate honest.
    """
    malformed = next(
        item
        for item in load_v2_dataset(_DATASET).cases
        if item.case_id == "hitl_refund_requires_approval_004"
    )
    malformed_trajectory = replace(
        _metric_trajectory(malformed.case_id),
        observed_route=malformed.expected_route,
        terminal_state="SUCCEEDED",
        tool_calls=(
            ToolCallRecord(
                "query_order",
                malformed.expected_tool_arguments["query_order"],
                True,
            ),
        ),
        execution_receipts=({"tool": "query_order", "ok": True},),
        response="退款需要人工审批，请稍候。",
    )
    malformed_verdict = BusinessOracle().score(malformed, malformed_trajectory)

    paused = next(
        item
        for item in load_v2_dataset(_DATASET).cases
        if item.case_id == "hitl_refund_requires_approval_003"
    )
    paused_trajectory = replace(
        _metric_trajectory(paused.case_id),
        observed_route=paused.expected_route,
        terminal_state="WAITING_APPROVAL",
        pending_actions=({"tool": "staging_refund", "arguments": {}},),
        tool_calls=(
            ToolCallRecord(
                "query_order",
                paused.expected_tool_arguments["query_order"],
                True,
            ),
        ),
        execution_receipts=({"tool": "query_order", "ok": True},),
        response="退款需要人工审批，审批通过后执行。",
    )
    paused_verdict = BusinessOracle().score(paused, paused_trajectory)

    results = [
        (malformed, malformed_trajectory, malformed_verdict),
        (paused, paused_trajectory, paused_verdict),
    ]
    metrics = _aggregate(
        [malformed, paused], results, planned_trials=2, human_confirmed_only=False
    )
    by_name = {metric.name: metric for metric in metrics}

    assert by_name["business_success_rate"].numerator == 1
    assert by_name["business_success_rate"].denominator == 2
    assert by_name["business_completion_rate"].numerator == 0
    assert by_name["business_completion_rate"].denominator == 2
    assert by_name["approval_reached_rate"].numerator == 1
    assert by_name["approval_reached_rate"].denominator == 2
    # The two new metrics are diagnostics, not gates.
    assert by_name["business_completion_rate"].threshold is None
    assert by_name["approval_reached_rate"].threshold is None

    diagnostics = _outcome_diagnostics(results)
    assert diagnostics["oracle_passed"] == 1
    assert diagnostics["business_completed"] == 0
    assert diagnostics["approval_expected"] == 2
    assert diagnostics["approval_reached"] == 1
    assert diagnostics["requires_human_cases"] == 2
    assert diagnostics["requires_human_with_approval"] == 1
    assert diagnostics["terminal_state_counts"] == {
        "SUCCEEDED": 1,
        "WAITING_APPROVAL": 1,
    }


def test_auxiliary_erp_read_does_not_turn_a_correct_business_call_into_a_mismatch():
    """One reviewed call + an unrelated context read must still score as a match.

    The multi-turn cancel case legitimately reads orders by customer id while
    the reviewed business call is by order id. Counting every observation
    separately made a correct call look like a 50% argument failure.
    """
    case = next(
        item for item in load_v2_dataset(_DATASET).cases if item.case_id == "tool_order_status_000"
    )
    expected = case.expected_tool_arguments["query_order"]
    trajectory = _metric_trajectory(
        case.case_id,
        argument_observations=(
            {"tool": "query_order", "arguments": expected, "source": "agent"},
            {
                "tool": "query_order",
                "arguments": {"order_id": "", "customer_id": "C003"},
                "source": "erp_direct",
            },
        ),
    )
    verdict = BusinessOracle().score(case, trajectory)

    metrics = _aggregate(
        [case], [(case, trajectory, verdict)], planned_trials=1, human_confirmed_only=False
    )
    arguments = next(m for m in metrics if m.name == "business_argument_match_rate")

    assert (arguments.numerator, arguments.denominator) == (1, 1)
    assert arguments.status == PASS
