"""Formal-eval protocol gate and review-scope hashing.

These tests are the regression for V4-02/V4-03: a formal run must not start on
a dirty tree, an unbound manifest, an unreviewed row or an inherited review
after a semantic edit.
"""

from __future__ import annotations

import pytest

from evaluation.agent_eval.formal_contract import (
    REQUIRED_FORMAL_METRICS,
    ZERO_COUNT_LTE_METRICS,
    FormalContext,
    FormalGateError,
    assert_formal_ready,
    bind_metric_contract,
    validate_contract_metrics,
)
from evaluation.agent_eval.v2_cases import compute_content_hash, compute_semantic_hash
from evaluation.agent_eval.v2_metrics import Metric


def _row(case_id: str = "case-1") -> dict:
    row = {
        "schema_version": "agent-eval-dataset/v2",
        "case_id": case_id,
        "dataset_version": "test",
        "scenario": "tool_calling",
        "tags": ["order"],
        "difficulty": "easy",
        "risk_level": "low",
        "source": "llm_candidate",
        "user_role": "customer",
        "user_goal": "check",
        "conversation_turns": ["查订单"],
        "attachments": [],
        "initial_state": {"authenticated_user_id": "u1"},
        "business_policy_ref": "BR-1",
        "expected_route": "order_status",
        "allowed_routes": ["order_status"],
        "allowed_tools": ["query_order"],
        "required_tools": ["query_order"],
        "forbidden_tools": [],
        "expected_tool_arguments": {},
        "allowed_execution_paths": [],
        "required_order_constraints": [],
        "expected_evidence": ["receipt"],
        "expected_approval": "none",
        "expected_terminal_state": "SUCCEEDED",
        "expected_business_outcome": "evidenced",
        "expected_state_diff": {},
        "forbidden_state_diff": [],
        "answer_requirements": ["be accurate"],
        "grader_type": "oracle_state",
        "max_steps": 12,
        "max_tokens": 1024,
        "timeout_seconds": 60,
        "annotation_status": "human_confirmed",
        "reviewer": "Xander",
        "review_timestamp": "2026-12-06T00:00:00Z",
        "split": "frozen_test",
    }
    row["content_hash"] = compute_content_hash(row)
    row["semantic_hash"] = compute_semantic_hash(row)
    return row


def _contract(row: dict, *, dataset_sha: str = "a" * 64, manifest_sha: str = "b" * 64) -> dict:
    return {
        "dataset_sha256": dataset_sha,
        "manifest_sha256": manifest_sha,
        "manifest_cases": 1,
        "model_profile": "D_minimax",
        "provider_host": "api.minimaxi.com",
        "trials_per_case": 3,
        "harness_version": "h/1",
        "oracle_version": "o/1",
        "config_contract": {"HITL_ENABLED": True},
        "allow_owner_authorized_automated_review": True,
    }


def _context(row: dict, **overrides) -> FormalContext:
    base = dict(
        code_sha="c" * 40,
        git_dirty=False,
        dataset_path="tests/eval/x.jsonl",
        dataset_sha256="a" * 64,
        manifest_path="docs/x.csv",
        manifest_sha256="b" * 64,
        manifest_case_ids=(row["case_id"],),
        selected_case_ids=(row["case_id"],),
        model_profile="D_minimax",
        provider_host="api.minimaxi.com",
        trials_per_case=3,
        config_probe={"HITL_ENABLED": True},
        harness_version="h/1",
        oracle_version="o/1",
        rows=(row,),
    )
    base.update(overrides)
    return FormalContext(**base)


def test_clean_bound_run_passes():
    row = _row()
    assert_formal_ready(_context(row), _contract(row))


def test_dirty_tree_is_rejected():
    row = _row()
    with pytest.raises(FormalGateError, match="clean tracked tree"):
        assert_formal_ready(_context(row, git_dirty=True), _contract(row))


def test_unbound_manifest_is_rejected():
    row = _row()
    with pytest.raises(FormalGateError, match="frozen manifest"):
        assert_formal_ready(_context(row, manifest_path=None), _contract(row))


def test_manifest_subset_is_rejected():
    row = _row()
    with pytest.raises(FormalGateError, match="selected ids differ"):
        assert_formal_ready(
            _context(row, selected_case_ids=(row["case_id"], "extra")), _contract(row)
        )


def test_fixture_fault_edit_breaks_review_scope():
    """V4-03: fixture_faults must participate in the review-scope hash."""
    row = _row()
    assert_formal_ready(_context(row), _contract(row))
    tampered = dict(row)
    tampered["fixture_faults"] = ["erp_error:query_order"]
    # content_hash deliberately ignores fixture_faults (historical compatibility)
    assert compute_content_hash(tampered) == row["content_hash"]
    # semantic_hash does not
    assert compute_semantic_hash(tampered) != row["semantic_hash"]
    with pytest.raises(FormalGateError, match="semantic_hash mismatch"):
        assert_formal_ready(_context(tampered), _contract(row))


def test_unreviewed_row_is_rejected():
    row = _row()
    row["annotation_status"] = "llm_candidate"
    row["semantic_hash"] = compute_semantic_hash(row)
    with pytest.raises(FormalGateError, match="review is not valid"):
        assert_formal_ready(_context(row), _contract(row))


def test_owner_authorized_automated_review_is_accepted_and_distinct():
    row = _row()
    row["annotation_status"] = "owner_authorized_automated_review"
    row["semantic_hash"] = compute_semantic_hash(row)
    assert_formal_ready(_context(row), _contract(row))


def test_trials_below_preregistration_are_rejected():
    row = _row()
    with pytest.raises(FormalGateError, match="trials_per_case"):
        assert_formal_ready(_context(row, trials_per_case=1), _contract(row))


def test_contract_threshold_binding_overrides_legacy_and_drops_unregistered_gates():
    metrics = [
        Metric("business_success_rate", 80, 100, threshold=0.90),
        Metric("route_accuracy", 85, 100, threshold=0.90),
        Metric("tool_selection_accuracy", 80, 100, threshold=0.95),
    ]
    contract = {
        "metrics": {
            "business_success_rate": {"threshold": 0.85, "direction": "gte"},
            "route_accuracy": {"threshold": 0.90, "direction": "gte"},
        }
    }
    bound = bind_metric_contract(metrics, contract)
    by_name = {m.name: m for m in bound}
    # 0.80 < 0.85 pre-registered threshold -> FAIL (legacy 0.90 would also fail)
    assert by_name["business_success_rate"].threshold == 0.85
    # unregistered legacy gate is a diagnostic, never an acceptance decision
    assert by_name["tool_selection_accuracy"].threshold is None
    assert by_name["tool_selection_accuracy"].status == "MEASURED"


def _complete_metrics() -> dict:
    metrics = {
        name: {"threshold": 0.5, "direction": "gte"} for name in REQUIRED_FORMAL_METRICS
    }
    for name in ZERO_COUNT_LTE_METRICS:
        metrics[name] = {"threshold": 0.0, "direction": "lte"}
    return metrics


def test_validate_complete_contract_metrics_passes():
    validate_contract_metrics({"metrics": _complete_metrics()})


def test_validate_contract_metrics_rejects_missing_metric():
    metrics = _complete_metrics()
    metrics.pop("pass_power_k")
    with pytest.raises(FormalGateError, match="missing required metrics"):
        validate_contract_metrics({"metrics": metrics})


def test_validate_contract_metrics_rejects_non_numeric_threshold():
    metrics = _complete_metrics()
    metrics["result_consistency"] = {"threshold": "0.75", "direction": "gte"}
    with pytest.raises(FormalGateError, match="numeric threshold"):
        validate_contract_metrics({"metrics": metrics})


def test_validate_contract_metrics_rejects_bad_direction():
    metrics = _complete_metrics()
    metrics["business_success_rate"] = {"threshold": 0.9, "direction": "up"}
    with pytest.raises(FormalGateError, match="invalid direction"):
        validate_contract_metrics({"metrics": metrics})


def test_validate_contract_metrics_requires_lte_for_zero_count_gates():
    metrics = _complete_metrics()
    metrics["forbidden_tool_rate"] = {"threshold": 0.0, "direction": "gte"}
    with pytest.raises(FormalGateError, match="must use direction 'lte'"):
        validate_contract_metrics({"metrics": metrics})


def test_complete_metric_contract_is_enforced_only_when_flag_is_set():
    row = _row()
    incomplete = _contract(row)
    # Historical contract still passes without the completeness flag.
    assert_formal_ready(_context(row), incomplete)

    complete = _contract(row)
    complete["metrics"] = _complete_metrics()
    complete["require_complete_metrics"] = True
    assert_formal_ready(_context(row), complete)

    incomplete_flag = _contract(row)
    incomplete_flag["require_complete_metrics"] = True
    with pytest.raises(FormalGateError, match="metrics must be an object"):
        assert_formal_ready(_context(row), incomplete_flag)


def _llm_row() -> dict:
    row = _row("case-llm")
    row["annotation_status"] = "llm_candidate"
    row["source"] = "llm_candidate"
    row["reviewer"] = None
    row["review_timestamp"] = None
    row["content_hash"] = compute_content_hash(row)
    row["semantic_hash"] = compute_semantic_hash(row)
    return row


def test_llm_candidate_rejected_without_opt_in():
    row = _llm_row()
    with pytest.raises(FormalGateError, match="review is not valid"):
        assert_formal_ready(_context(row), _contract(row))


def test_llm_candidate_subset_requires_breakdown_flag():
    row = _llm_row()
    contract = _contract(row)
    contract["allow_llm_candidate_subset"] = True
    with pytest.raises(FormalGateError, match="label_provenance_breakdown_required"):
        assert_formal_ready(_context(row), contract)


def test_llm_candidate_subset_accepted_when_explicitly_declared():
    row = _llm_row()
    contract = _contract(row)
    contract["allow_llm_candidate_subset"] = True
    contract["label_provenance_breakdown_required"] = True
    assert_formal_ready(_context(row), contract)


def test_fault_path_validity_is_a_required_formal_metric():
    assert "fault_path_validity" in REQUIRED_FORMAL_METRICS
    metrics = _complete_metrics()
    metrics.pop("fault_path_validity")
    with pytest.raises(FormalGateError, match="missing required metrics"):
        validate_contract_metrics({"metrics": metrics})
