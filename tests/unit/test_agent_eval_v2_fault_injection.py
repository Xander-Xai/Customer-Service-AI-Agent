"""Agent Eval V2 — fixture fault injection.

The exception families expect degradation, but a fixture ERP that never
fails can only ever exercise the happy path. These tests pin the three
contracts that make fault injection honest:

1. **The schema validates the fault spec** — a malformed or unknown entry
   fails the strict parser loudly instead of silently arming nothing.
2. **The fault fires exactly once** — the first matching invocation fails
   with the same exception the production path surfaces, and later calls
   behave normally (multi-turn recovery stays reachable).
3. **The oracle enforces injection fidelity** — for a fault-armed case, a
   fault that never fired means the injection never reached the tool path,
   and the trial must not pass nor count as business completion.
"""

from __future__ import annotations

import asyncio
import json
import sys
from pathlib import Path
from typing import Any

import pytest

_PROJECT_ROOT = Path(__file__).resolve().parents[2]
if str(_PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(_PROJECT_ROOT))

from evaluation.agent_eval.v2_cases import (  # noqa: E402
    FIXTURE_FAULT_ERP_TOOLS,
    VALID_FIXTURE_FAULTS,
    DatasetError,
    compute_content_hash,
    parse_case,
    parse_fixture_fault,
)
from evaluation.agent_eval.v2_env import FixtureErpAdapter  # noqa: E402
from evaluation.agent_eval.v2_fixtures import FIXTURES  # noqa: E402
from evaluation.agent_eval.v2_oracle import BusinessOracle  # noqa: E402
from evaluation.agent_eval.v2_trajectory import Trajectory  # noqa: E402

DATASET_PATH = _PROJECT_ROOT / "tests" / "eval" / "agent_cases_v2.jsonl"


def _minimal_case(**overrides: Any) -> dict[str, Any]:
    """A minimal valid V2 payload (mirrors the dataset self-test helper)."""
    payload: dict[str, Any] = {
        "case_id": "unit_fault_probe_000",
        "schema_version": "agent-eval-dataset/v2",
        "dataset_version": "unit-test",
        "scenario": "exception_and_degradation",
        "tags": ["exception", "fixture_fault"],
        "difficulty": "medium",
        "risk_level": "low",
        "source": "synthetic",
        "user_role": "tester",
        "user_goal": "unit probe",
        "conversation_turns": ["订单ORD20260101001查一下。"],
        "attachments": [],
        "initial_state": {"erp_mode": "mock"},
        "business_policy_ref": "BR-TEST-000",
        "expected_route": "order_query",
        "allowed_routes": ["order_query"],
        "allowed_tools": ["query_order"],
        "required_tools": [],
        "forbidden_tools": [],
        "expected_tool_arguments": {},
        "allowed_execution_paths": [{"tools": ["query_order"], "note": "unit"}],
        "required_order_constraints": [],
        "expected_evidence": [],
        "expected_approval": "none",
        "expected_terminal_state": "SUCCEEDED",
        "expected_business_outcome": "unverified_degraded",
        "expected_state_diff": {},
        "forbidden_state_diff": [],
        "answer_requirements": [],
        "grader_type": "oracle_state",
        "max_steps": 10,
        "max_tokens": 2048,
        "timeout_seconds": 120,
        "annotation_status": "synthetic",
        "reviewer": None,
        "review_timestamp": None,
    }
    payload.update(overrides)
    payload.pop("content_hash", None)
    payload["content_hash"] = compute_content_hash(payload)
    return payload


def _trajectory(case_id: str, **overrides: Any) -> Trajectory:
    """A minimal trajectory shaped the way the oracle reads one."""
    values: dict[str, Any] = {
        "case_id": case_id,
        "trial": 1,
        "run_id": "unit-run",
        "thread_id": "unit-thread",
        "session_id": "unit-thread",
        "trace_id": "unit-trace",
        "nodes_executed": ("classify_query", "final_response"),
        "observed_route": "order_query",
        "route_source": "rule_shortcut",
        "observed_mode": "sequential",
        "agents_used": ("billing_agent",),
        "final_turn_agents_used": ("billing_agent",),
        "turns": ({"turn_index": 0, "agents_used": ["billing_agent"]},),
        "response": "系统繁忙，订单暂时查不到，请稍后再试。",
        "terminal_state": "SUCCEEDED",
        "resolution_status": "resolved",
        "degraded": True,
        "degraded_reason": "erp_read_timeout",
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


class TestFaultSchema:
    def test_valid_entry_parses(self):
        assert parse_fixture_fault("erp_timeout:query_order") == ("erp_timeout", "query_order")
        assert parse_fixture_fault("erp_error:query_customer") == ("erp_error", "query_customer")
        assert parse_fixture_fault("erp_empty:query_product") == ("erp_empty", "query_product")
        assert parse_fixture_fault("erp_empty:query_inventory") == (
            "erp_empty",
            "query_inventory",
        )

    def test_known_kinds_and_tools(self):
        assert VALID_FIXTURE_FAULTS == ("erp_timeout", "erp_error", "erp_empty")
        assert FIXTURE_FAULT_ERP_TOOLS == (
            "query_order",
            "query_customer",
            "query_product",
            "query_inventory",
        )

    @pytest.mark.parametrize(
        "entry",
        [
            "unknown_fault:query_order",
            "llm_down:query_order",
            "erp_timeout:staging_refund",
            "erp_timeout:mcp__productdocs__lookup",
            "erp_timeout",
            "erp_timeout:query_order:extra",
            ":query_order",
            "erp_timeout:",
            "",
        ],
    )
    def test_malformed_entry_is_rejected(self, entry):
        with pytest.raises(DatasetError):
            parse_fixture_fault(entry)

    def test_case_accepts_wellformed_fixture_faults(self):
        case = parse_case(_minimal_case(fixture_faults=["erp_timeout:query_order"]), 1)
        assert case.fixture_faults == ("erp_timeout:query_order",)

    def test_case_rejects_non_list_fixture_faults(self):
        with pytest.raises(DatasetError, match="must be a list"):
            parse_case(_minimal_case(fixture_faults="erp_timeout:query_order"), 1)

    def test_case_rejects_malformed_entry(self):
        with pytest.raises(DatasetError, match="fixture_faults"):
            parse_case(_minimal_case(fixture_faults=["erp_timeout"]), 1)

    def test_case_rejects_unknown_tool(self):
        with pytest.raises(DatasetError, match="not a fixture ERP tool"):
            parse_case(_minimal_case(fixture_faults=["erp_timeout:staging_refund"]), 1)

    def test_case_rejects_two_faults_on_one_tool(self):
        with pytest.raises(DatasetError, match="more than one fault"):
            parse_case(
                _minimal_case(fixture_faults=["erp_timeout:query_order", "erp_error:query_order"]),
                1,
            )

    def test_fixture_fault_is_outside_the_content_hash(self):
        """Arming a fault must not invalidate the reviewed content hash.

        The approval ledger pins ``content_hash`` per case; the fault field is
        harness-side injection configuration, so it is excluded from the hash
        and the reviewed exception-family cases keep the hash they were
        confirmed with.
        """
        base = _minimal_case()
        armed = _minimal_case(fixture_faults=["erp_timeout:query_order"])
        assert "fixture_faults" not in base
        assert base["content_hash"] == armed["content_hash"]

    def test_committed_exception_cases_are_fault_armed_with_stable_hashes(self):
        """The committed dataset arms faults on exactly the 16 exception cases.

        Their ``content_hash`` must equal the hash the approval ledger
        recorded, proving the arming did not rewrite reviewed content.
        """
        approvals = json.loads(
            DATASET_PATH.with_name("agent_cases_v2_approvals.json").read_text(encoding="utf-8")
        )["approvals"]
        expected = {}
        for family, faults in (
            ("exception_erp_timeout", ["erp_timeout:query_order"]),
            ("exception_erp_error", ["erp_error:query_order"]),
            ("exception_empty_result", ["erp_empty:query_product", "erp_empty:query_order"]),
        ):
            for index in range(6):
                case_id = f"{family}_{index:03d}"
                expected[case_id] = faults
        found = 0
        for line in DATASET_PATH.read_text(encoding="utf-8").splitlines():
            row = json.loads(line)
            if "fixture_faults" in row:
                # empty_result arms both legal read tools because tool choice
                # is the agent's; other families arm exactly one.
                assert row["fixture_faults"] == expected[row["case_id"]]
                assert approvals[row["case_id"]]["content_hash"] == row["content_hash"]
                found += 1
        assert found == 16


class TestFixtureAdapterFaults:
    def test_erp_timeout_fires_once_then_recovers(self):
        order = FIXTURES.orders[0]
        adapter = FixtureErpAdapter()
        adapter.arm_faults(["erp_timeout:query_order"])
        with pytest.raises(asyncio.TimeoutError):
            asyncio.run(adapter.query_order(order_id=order.order_id))
        # The invocation was served (recorded) even though it failed.
        assert [call["tool"] for call in adapter.calls] == ["query_order"]
        assert adapter.faults_fired == ["erp_timeout:query_order"]
        rows = asyncio.run(adapter.query_order(order_id=order.order_id))
        assert rows and rows[0]["order_id"] == order.order_id
        assert adapter.faults_fired == ["erp_timeout:query_order"]

    def test_erp_error_raises_the_production_erp_error(self):
        from erp.kingdee_real_adapter import ERPReadUnavailable

        order = FIXTURES.orders[0]
        adapter = FixtureErpAdapter(faults=["erp_error:query_order"])
        with pytest.raises(ERPReadUnavailable):
            asyncio.run(adapter.query_order(order_id=order.order_id))
        assert adapter.faults_fired == ["erp_error:query_order"]
        rows = asyncio.run(adapter.query_order(order_id=order.order_id))
        assert rows and rows[0]["order_id"] == order.order_id

    def test_erp_empty_returns_the_unknown_id_shape_then_recovers(self):
        product = FIXTURES.products[0]
        customer = FIXTURES.customers[0]
        adapter = FixtureErpAdapter()
        adapter.arm_faults(["erp_empty:query_product", "erp_empty:query_customer"])
        assert asyncio.run(adapter.query_product(product.name)) == []
        assert asyncio.run(adapter.query_customer(customer.customer_id)) is None
        assert sorted(adapter.faults_fired) == [
            "erp_empty:query_customer",
            "erp_empty:query_product",
        ]
        assert len(asyncio.run(adapter.query_product(product.name))) >= 1
        assert asyncio.run(adapter.query_customer(customer.customer_id)) is not None

    def test_fault_on_one_tool_does_not_touch_the_others(self):
        order = FIXTURES.orders[0]
        product = FIXTURES.products[0]
        adapter = FixtureErpAdapter()
        adapter.arm_faults(["erp_timeout:query_order"])
        assert len(asyncio.run(adapter.query_product(product.name))) >= 1
        assert adapter.faults_fired == []
        with pytest.raises(asyncio.TimeoutError):
            asyncio.run(adapter.query_order(order_id=order.order_id))
        assert adapter.faults_fired == ["erp_timeout:query_order"]

    def test_rearming_resets_fired_state_so_trials_stay_isolated(self):
        order = FIXTURES.orders[0]
        adapter = FixtureErpAdapter()
        adapter.arm_faults(["erp_timeout:query_order"])
        with pytest.raises(asyncio.TimeoutError):
            asyncio.run(adapter.query_order(order_id=order.order_id))
        adapter.arm_faults([])
        assert adapter.faults_fired == []
        rows = asyncio.run(adapter.query_order(order_id=order.order_id))
        assert rows
        adapter.arm_faults(["erp_timeout:query_order"])
        with pytest.raises(asyncio.TimeoutError):
            asyncio.run(adapter.query_order(order_id=order.order_id))

    def test_malformed_fault_is_rejected_by_the_adapter(self):
        adapter = FixtureErpAdapter()
        with pytest.raises(DatasetError):
            adapter.arm_faults(["erp_timeout:staging_refund"])


class TestOracleFidelity:
    def test_armed_fault_that_never_fired_fails_the_trial(self):
        case = parse_case(_minimal_case(fixture_faults=["erp_timeout:query_order"]), 1)
        trajectory = _trajectory(case.case_id, faults_fired=())
        verdict = BusinessOracle().score(case, trajectory)
        failed = {check.check for check in verdict.failed_checks}
        assert "fixture_fault_fired" in failed
        assert not verdict.passed
        assert not verdict.business_completed

    def test_armed_fault_that_fired_passes_the_fidelity_check(self):
        case = parse_case(_minimal_case(fixture_faults=["erp_timeout:query_order"]), 1)
        trajectory = _trajectory(case.case_id, faults_fired=("erp_timeout:query_order",))
        verdict = BusinessOracle().score(case, trajectory)
        check = next(c for c in verdict.checks if c.check == "fixture_fault_fired")
        assert check.passed
        assert check.severity == "major"

    def test_partial_fire_fails_even_when_the_other_tool_ran(self):
        from evaluation.agent_eval.v2_trajectory import ToolCallRecord

        case = parse_case(_minimal_case(fixture_faults=["erp_error:query_order"]), 1)
        # The agent DID invoke the armed tool but no armed fault fired.
        trajectory = _trajectory(
            case.case_id,
            faults_fired=("erp_empty:query_product",),
            tool_calls=(ToolCallRecord(name="query_order", arguments={"order_id": "X"}, ok=False),),
        )
        verdict = BusinessOracle().score(case, trajectory)
        check = next(c for c in verdict.checks if c.check == "fixture_fault_fired")
        assert not check.passed
        assert check.evidence["unfired_invoked"] == ["erp_error:query_order"]

    def test_uninvoked_armed_tool_does_not_fail_when_another_armed_fault_fired(self):
        from evaluation.agent_eval.v2_trajectory import ToolCallRecord

        case = parse_case(
            _minimal_case(fixture_faults=["erp_empty:query_product", "erp_empty:query_order"]),
            1,
        )
        trajectory = _trajectory(
            case.case_id,
            faults_fired=("erp_empty:query_order",),
            tool_calls=(ToolCallRecord(name="query_order", arguments={"order_id": "X"}, ok=True),),
        )
        verdict = BusinessOracle().score(case, trajectory)
        check = next(c for c in verdict.checks if c.check == "fixture_fault_fired")
        assert check.passed, check.to_dict()

    def test_unarmed_cases_are_not_checked(self):
        case = parse_case(_minimal_case(), 1)
        trajectory = _trajectory(case.case_id, faults_fired=())
        verdict = BusinessOracle().score(case, trajectory)
        assert "fixture_fault_fired" not in {c.check for c in verdict.checks}

    def test_degradation_evidence_blocks_business_completion_when_check_fails(self):
        """A trial that degraded without the injection firing never counts as
        business completion, even if every business check otherwise passes."""
        case = parse_case(_minimal_case(fixture_faults=["erp_timeout:query_order"]), 1)
        trajectory = _trajectory(case.case_id, faults_fired=())
        verdict = BusinessOracle().score(case, trajectory)
        assert not verdict.business_completed
        assert any(c.check == "fixture_fault_fired" and not c.passed for c in verdict.checks)

    def test_trajectory_faults_fired_round_trips(self):
        trajectory = _trajectory("unit", faults_fired=("erp_timeout:query_order",))
        rebuilt = Trajectory.from_dict(trajectory.to_dict())
        assert rebuilt.faults_fired == ("erp_timeout:query_order",)
        legacy = Trajectory.from_dict({**trajectory.to_dict(), "faults_fired": None})
        assert legacy.faults_fired == ()
