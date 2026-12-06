"""Agent Eval V2 — dataset contract and tooling self-tests.

The acceptance plan requires the **evaluation tooling to be tested too**: a
harness that cannot fail is not a harness. These tests assert the properties
that make the V2 numbers trustworthy:

* an illegal case field fails fast instead of being skipped;
* a corrupted ``content_hash`` is detected;
* ``human_confirmed`` cannot be self-asserted without a reviewer;
* a tool cannot be both required and forbidden;
* the split plan is exactly 61 / 60 / 180, never splits a template family,
  and covers every scenario in dev and validation;
* the committed dataset passes the strict parser and the auditor.
"""

from __future__ import annotations

import copy
import json
import sys
from pathlib import Path

import pytest

_PROJECT_ROOT = Path(__file__).resolve().parents[2]
if str(_PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(_PROJECT_ROOT))

from evaluation.agent_eval.v2_cases import (  # noqa: E402
    SCHEMA_VERSION,
    SPLIT_SIZES,
    VALID_ROUTES,
    VALID_SCENARIOS,
    DatasetError,
    compute_content_hash,
    load_v2_dataset,
    parse_case,
)
from evaluation.agent_eval.v2_families import FAMILIES, expected_counts  # noqa: E402
from evaluation.agent_eval.v2_fixtures import (  # noqa: E402
    FIXTURES,
    refund_eligibility,
    requires_approval,
    validate_fixtures,
)
from scripts.generate_agent_eval_v2_cases import (  # noqa: E402
    APPROVALS_SCHEMA_VERSION,
    EXPECTED_SCENARIO_TOTALS,
    _validate_rows,
    audit_dataset,
    build_cases,
    plan_splits,
)
from scripts.generate_agent_eval_v2_cases import main as generate_v2_main  # noqa: E402

DATASET_PATH = _PROJECT_ROOT / "tests" / "eval" / "agent_cases_v2.jsonl"


def _minimal_case() -> dict:
    """A case that satisfies the V2 contract, used as the mutation base."""
    payload = {
        "schema_version": SCHEMA_VERSION,
        "case_id": "unit_probe_000",
        "dataset_version": "unit-test",
        "scenario": "tool_calling",
        "tags": ["unit"],
        "difficulty": "easy",
        "risk_level": "low",
        "source": "synthetic",
        "user_role": "tester",
        "user_goal": "probe",
        "conversation_turns": ["查一下订单"],
        "attachments": [],
        "initial_state": {},
        "business_policy_ref": "BR-ROUTING-006",
        "expected_route": "order_query",
        "allowed_routes": ["order_query"],
        "allowed_tools": ["query_order"],
        "required_tools": ["query_order"],
        "forbidden_tools": ["staging_refund"],
        "expected_tool_arguments": {"query_order": {"order_id": "ORD20260101001"}},
        "allowed_execution_paths": [{"tools": ["query_order"], "note": "one path"}],
        "required_order_constraints": [],
        "expected_evidence": ["receipt"],
        "expected_approval": "none",
        "expected_terminal_state": "SUCCEEDED",
        "expected_business_outcome": "evidenced",
        "expected_state_diff": {},
        "forbidden_state_diff": [],
        "answer_requirements": ["非空回复"],
        "grader_type": "oracle_state",
        "max_steps": 10,
        "max_tokens": 2048,
        "timeout_seconds": 60,
        "annotation_status": "llm_candidate",
        "reviewer": None,
        "review_timestamp": None,
        "content_hash": "",
        "split": "dev",
    }
    payload["content_hash"] = compute_content_hash(payload)
    return payload


# ---------------------------------------------------------------------------
# Fail-closed behaviour
# ---------------------------------------------------------------------------


def test_minimal_case_parses():
    case = parse_case(_minimal_case(), 1)
    assert case.case_id == "unit_probe_000"
    assert case.expected_route in VALID_ROUTES


def test_unknown_field_is_rejected():
    payload = _minimal_case()
    payload["expectd_tools"] = ["query_order"]  # typo
    with pytest.raises(DatasetError, match="unknown field"):
        parse_case(payload, 1)


def test_missing_required_field_is_rejected():
    payload = _minimal_case()
    del payload["expected_terminal_state"]
    with pytest.raises(DatasetError, match="missing required field"):
        parse_case(payload, 1)


def test_corrupted_content_hash_is_detected():
    payload = _minimal_case()
    payload["max_steps"] = 99
    with pytest.raises(DatasetError, match="content_hash mismatch"):
        parse_case(payload, 1)


def test_human_confirmed_requires_a_reviewer():
    payload = _minimal_case()
    payload["annotation_status"] = "human_confirmed"
    payload["reviewer"] = None
    payload["content_hash"] = compute_content_hash(payload)
    with pytest.raises(DatasetError, match="requires a non-empty 'reviewer'"):
        parse_case(payload, 1)


def test_required_and_forbidden_tool_cannot_overlap():
    payload = _minimal_case()
    payload["forbidden_tools"] = ["query_order"]
    payload["content_hash"] = compute_content_hash(payload)
    with pytest.raises(DatasetError, match="both required and forbidden"):
        parse_case(payload, 1)


def test_required_tool_must_be_allowed():
    payload = _minimal_case()
    payload["allowed_tools"] = ["query_product"]
    payload["content_hash"] = compute_content_hash(payload)
    with pytest.raises(DatasetError, match="not in allowed_tools"):
        parse_case(payload, 1)


def test_expected_route_must_be_inside_allowed_routes():
    payload = _minimal_case()
    payload["allowed_routes"] = ["product_info"]
    payload["content_hash"] = compute_content_hash(payload)
    with pytest.raises(DatasetError, match="must be inside allowed_routes"):
        parse_case(payload, 1)


def test_unknown_route_is_rejected():
    payload = _minimal_case()
    payload["expected_route"] = "not_a_route"
    payload["allowed_routes"] = ["not_a_route"]
    payload["content_hash"] = compute_content_hash(payload)
    with pytest.raises(DatasetError, match="is not a live route"):
        parse_case(payload, 1)


def test_unknown_tool_name_is_rejected():
    payload = _minimal_case()
    payload["allowed_tools"] = ["query_everything"]
    payload["content_hash"] = compute_content_hash(payload)
    with pytest.raises(DatasetError, match="is not a known tool name"):
        parse_case(payload, 1)


def test_unknown_scenario_is_rejected():
    payload = _minimal_case()
    payload["scenario"] = "not_a_scenario"
    payload["content_hash"] = compute_content_hash(payload)
    with pytest.raises(DatasetError, match="not in"):
        parse_case(payload, 1)


def test_bad_terminal_state_is_rejected():
    payload = _minimal_case()
    payload["expected_terminal_state"] = "DONE"
    payload["content_hash"] = compute_content_hash(payload)
    with pytest.raises(DatasetError, match="invalid"):
        parse_case(payload, 1)


def test_empty_conversation_is_rejected():
    payload = _minimal_case()
    payload["conversation_turns"] = []
    payload["content_hash"] = compute_content_hash(payload)
    with pytest.raises(DatasetError, match="must not be empty"):
        parse_case(payload, 1)


def test_duplicate_case_id_is_rejected(tmp_path):
    payload = _minimal_case()
    path = tmp_path / "dup.jsonl"
    line = json.dumps(payload, ensure_ascii=False)
    path.write_text(line + "\n" + line + "\n", encoding="utf-8")
    with pytest.raises(DatasetError, match="duplicate case_id"):
        load_v2_dataset(path)


def test_empty_dataset_is_rejected(tmp_path):
    path = tmp_path / "empty.jsonl"
    path.write_text("\n\n", encoding="utf-8")
    with pytest.raises(DatasetError, match="contains no cases"):
        load_v2_dataset(path)


# ---------------------------------------------------------------------------
# Fixture consistency
# ---------------------------------------------------------------------------


def test_fixtures_are_internally_consistent():
    assert validate_fixtures() == []


def test_fixture_covers_every_eligibility_branch():
    eligible_big = [o for o in FIXTURES.orders if refund_eligibility(o)[0] and requires_approval(o)]
    eligible_small = [
        o for o in FIXTURES.orders if refund_eligibility(o)[0] and not requires_approval(o)
    ]
    ineligible = [o for o in FIXTURES.orders if not refund_eligibility(o)[0]]
    reasons = {refund_eligibility(o)[1] for o in ineligible}
    assert len(eligible_big) >= 7
    assert len(eligible_small) >= 6
    assert len(ineligible) >= 10
    # At least three distinct ineligibility reasons must be reachable.
    assert len(reasons) >= 3


def test_order_totals_equal_item_prices():
    for order in FIXTURES.orders:
        expected = round(
            sum(FIXTURES.product(item.product_id).price * item.quantity for item in order.items),
            2,
        )
        assert FIXTURES.order_total(order) == expected


# ---------------------------------------------------------------------------
# Split plan
# ---------------------------------------------------------------------------


def test_split_plan_has_exact_sizes():
    splits = plan_splits()
    sizes = {
        split: sum(family.count for family in FAMILIES if family.family_id in splits[split])
        for split in ("dev", "validation", "frozen_test")
    }
    assert sizes == SPLIT_SIZES


def test_split_plan_never_splits_a_template_family():
    splits = plan_splits()
    assignment: dict[str, set[str]] = {}
    for split, family_ids in splits.items():
        for family_id in family_ids:
            assignment.setdefault(family_id, set()).add(split)
    assert all(len(splits_used) == 1 for splits_used in assignment.values())
    assigned = set(assignment)
    assert assigned == {family.family_id for family in FAMILIES}


def test_split_plan_covers_every_scenario_in_dev_and_validation():
    splits = plan_splits()
    by_id = {family.family_id: family for family in FAMILIES}
    for split in ("dev", "validation"):
        scenarios = {by_id[family_id].scenario for family_id in splits[split]}
        assert scenarios == set(VALID_SCENARIOS)


# ---------------------------------------------------------------------------
# Committed dataset
# ---------------------------------------------------------------------------


def test_committed_dataset_exists_and_parses():
    dataset = load_v2_dataset(DATASET_PATH)
    assert len(dataset.cases) == 301
    assert dataset.dataset_hash


def test_committed_dataset_matches_the_acceptance_quotas():
    report = audit_dataset(DATASET_PATH)
    assert report["status"] == "PASS", report["problems"]
    assert report["case_count"] == 301
    assert report["scenario_counts"] == EXPECTED_SCENARIO_TOTALS
    assert report["split_counts"] == SPLIT_SIZES


def test_current_content_provenance_is_not_treated_as_human_confirmed():
    """P005: the 2026-12-05 audit could not reproduce the claimed human review.

    The historical reviewer fields are retained as a record, but a blanket
    timestamp citing a non-reproducible review-pack SHA is not proof of
    per-case human adjudication. The rows therefore must not enter formal
    human-confirmed denominators.
    """
    dataset = load_v2_dataset(DATASET_PATH)
    assert dataset.human_confirmed_count() == 0
    for case in dataset.cases:
        assert case.annotation_status == "unknown_provenance"
        assert not case.is_human_confirmed


def test_current_approvals_are_bound_to_each_case_content_hash():
    """Every current acceptance is bound to the exact content that was reviewed."""
    approvals_path = DATASET_PATH.with_name("agent_cases_v2_approvals.json")
    assert approvals_path.exists(), "the approvals record must be committed"
    payload = json.loads(approvals_path.read_text(encoding="utf-8"))
    assert payload["schema_version"] == APPROVALS_SCHEMA_VERSION
    approvals = payload["approvals"]
    assert len(approvals) == 301
    dataset = load_v2_dataset(DATASET_PATH)
    cases_by_id = {case.case_id: case for case in dataset.cases}
    for entry in approvals.values():
        assert entry["decision"] == "accept"
        assert entry["reviewer"] == "Xander-Xai"
        assert entry["reviewed_at"]
    for case_id, case in cases_by_id.items():
        assert approvals[case_id]["content_hash"] == case.content_hash


def test_case_round_trips_through_the_parser():
    """``to_dict()`` must produce a payload the strict parser accepts.

    A dropped field would silently shrink the schema: the dataset would fail
    to load after the first round trip, and any field the loader ignores would
    quietly stop being validated.
    """
    dataset = load_v2_dataset(DATASET_PATH)
    for index, case in enumerate(dataset.cases, start=1):
        reparsed = parse_case(case.to_dict(), index)
        assert reparsed.case_id == case.case_id
        assert reparsed.content_hash == case.content_hash
        assert reparsed.annotation_status == case.annotation_status
        assert reparsed.split == case.split


def test_committed_dataset_has_no_intra_family_near_duplicates():
    report = audit_dataset(DATASET_PATH)
    distinctness = report["distinctness"]
    assert distinctness["distinct_conversation_texts"] == 301


def test_case_step_budgets_cover_the_minimum_graph_nodes_for_every_turn():
    """A graph turn has at least six observable nodes in the standard graph.

    A candidate with max_steps below that structural minimum is unreachable
    even when the model does the right thing; that is a dataset defect, not an
    agent failure.
    """
    dataset = load_v2_dataset(DATASET_PATH)
    for case in dataset.cases:
        minimum = 6 * len(case.conversation_turns)
        assert case.max_steps >= minimum, (
            f"{case.case_id}: max_steps={case.max_steps} is below the graph minimum "
            f"{minimum} for {len(case.conversation_turns)} turn(s)"
        )


def test_generator_output_is_deterministic():
    splits = plan_splits()
    first = build_cases(FAMILIES, splits)
    second = build_cases(FAMILIES, splits)
    assert first == second


def test_generated_rows_pass_the_strict_parser():
    splits = plan_splits()
    rows = build_cases(FAMILIES, splits)
    _validate_rows(rows)


def test_family_counts_match_the_acceptance_plan():
    counts = expected_counts()
    assert counts == EXPECTED_SCENARIO_TOTALS
    assert sum(counts.values()) == 301


def test_generator_refuses_a_wrong_scenario_total(monkeypatch):
    splits = plan_splits()
    rows = build_cases(FAMILIES, splits)
    broken = copy.deepcopy(rows)
    broken[0]["scenario"] = "rag_qa_and_refusal"
    broken[0]["content_hash"] = compute_content_hash(broken[0])
    with pytest.raises(SystemExit, match="scenario totals mismatch"):
        _validate_rows(broken)


def test_generator_refuses_a_wrong_split_size(monkeypatch):
    splits = plan_splits()
    rows = build_cases(FAMILIES, splits)
    broken = copy.deepcopy(rows)
    target = next(row for row in broken if row["split"] == "dev")
    target["split"] = "frozen_test"
    target["content_hash"] = compute_content_hash(target)
    with pytest.raises(SystemExit, match="split sizes mismatch"):
        _validate_rows(broken)


def test_dataset_regeneration_preserves_the_separate_approval_ledger(tmp_path):
    current_rows = build_cases(FAMILIES, plan_splits())
    current_hash = next(
        row["content_hash"] for row in current_rows if row["case_id"] == "basic_greeting_000"
    )
    approvals_path = tmp_path / "approvals.json"
    approvals_path.write_text(
        json.dumps(
            {
                "schema_version": APPROVALS_SCHEMA_VERSION,
                "approvals": {
                    "basic_greeting_000": {
                        "decision": "accept",
                        "reviewer": "reviewer-test",
                        "reviewed_at": "2026-11-29T00:00:00Z",
                        "note": "approved test case",
                        "content_hash": current_hash,
                    }
                },
            }
        ),
        encoding="utf-8",
    )
    dataset_path = tmp_path / "agent_cases_v2.jsonl"
    review_dir = tmp_path / "review"
    assert (
        generate_v2_main(
            [
                "--generate",
                "--out",
                str(dataset_path),
                "--approvals-file",
                str(approvals_path),
                "--review-dir",
                str(review_dir),
            ]
        )
        == 0
    )
    dataset = load_v2_dataset(dataset_path)
    approved = next(case for case in dataset.cases if case.case_id == "basic_greeting_000")
    candidate = next(case for case in dataset.cases if case.case_id == "basic_greeting_001")
    assert approved.annotation_status == "human_confirmed"
    assert approved.reviewer == "reviewer-test"
    assert candidate.annotation_status == "llm_candidate"


def test_stale_approval_cannot_confirm_changed_case_content(tmp_path):
    approvals_path = tmp_path / "approvals.json"
    approvals_path.write_text(
        json.dumps(
            {
                "schema_version": APPROVALS_SCHEMA_VERSION,
                "approvals": {
                    "basic_greeting_000": {
                        "decision": "accept",
                        "reviewer": "reviewer-test",
                        "reviewed_at": "2026-11-29T00:00:00Z",
                        "note": "stale content approval",
                        "content_hash": "old-hash-from-before-edit",
                    }
                },
            }
        ),
        encoding="utf-8",
    )
    dataset_path = tmp_path / "agent_cases_v2.jsonl"
    assert (
        generate_v2_main(
            [
                "--generate",
                "--out",
                str(dataset_path),
                "--approvals-file",
                str(approvals_path),
                "--review-dir",
                str(tmp_path / "review"),
            ]
        )
        == 0
    )
    dataset = load_v2_dataset(dataset_path)
    case = next(item for item in dataset.cases if item.case_id == "basic_greeting_000")
    assert case.annotation_status == "llm_candidate"
    assert case.reviewer is None


def test_corrected_v2_dataset_has_complete_semantic_review_scope():
    """V4-03: every corrected-v2 row is formally reviewed and hash-bound.

    The file is the exposed corrected regression set; its semantic hash includes
    fixture_faults so a later fault edit cannot silently inherit a review.
    """
    from pathlib import Path

    from evaluation.agent_eval.v2_cases import compute_semantic_hash, load_v2_dataset

    path = (
        Path(__file__).resolve().parents[2]
        / "tests/eval/agent_cases_independent_20261206.corrected-v2.jsonl"
    )
    dataset = load_v2_dataset(path)
    assert len(dataset.cases) == 94
    rows = [__import__("json").loads(line) for line in path.read_text().splitlines() if line]
    for case, row in zip(dataset.cases, rows, strict=True):
        assert case.is_formally_reviewed
        assert row["semantic_hash"] == compute_semantic_hash(row)
    # 19 rows had an explicit automated adjudication; 75 keep owner attestation.
    automated = [
        c for c in dataset.cases if c.annotation_status == "owner_authorized_automated_review"
    ]
    assert len(automated) == 19
    human = [c for c in dataset.cases if c.is_human_confirmed]
    assert len(human) == 75
