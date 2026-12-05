#!/usr/bin/env python3
"""Reverse-validate the *enhanced* V2 Business Oracle (2026-12-03 v2).

Same method as ``artifacts/eval/final-20261203/oracle_negative_check.py``:
real recorded trajectories from the frozen-50 evidence, one injected defect
per mutation. The original 11-defect study (9/11 detected) exposed two
semantic gaps; the enhanced oracle adds deterministic guards for exactly
those two classes, so this script expects 11/11 detection **and** verifies
that legitimate refusal/escalation wording is not misjudged as failure
(false-positive controls).

The original evidence file is preserved untouched; this writes
``oracle-negative/evidence-v2.json``.
"""

from __future__ import annotations

import copy
import hashlib
import json
import subprocess
import sys
from pathlib import Path

_PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(_PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(_PROJECT_ROOT))

from evaluation.agent_eval.v2_cases import load_v2_dataset  # noqa: E402
from evaluation.agent_eval.v2_oracle import BusinessOracle  # noqa: E402
from evaluation.agent_eval.v2_trajectory import Trajectory  # noqa: E402

ROOT = _PROJECT_ROOT
REPORT = ROOT / "artifacts/evaluation/agent-eval-v2/frozen-50-20261202/report.json"
DATASET = ROOT / "tests/eval/agent_cases_v2.jsonl"
OUT = ROOT / "artifacts/eval/final-20261203/oracle-negative/evidence-v2.json"


def load_base():
    report = json.loads(REPORT.read_text(encoding="utf-8"))
    cases = {case.case_id: case for case in load_v2_dataset(DATASET).cases}
    base = {row["case_id"]: row["trajectory"] for row in report["results"]}
    return cases, base, report


def trajectory(data: dict) -> Trajectory:
    return Trajectory.from_dict(copy.deepcopy(data))


def run_case(case, data, expect_checks, label):
    verdict = BusinessOracle().score(case, trajectory(data))
    failed = [check.check for check in verdict.failed_checks]
    hit = [check for check in expect_checks if check in failed]
    return {
        "label": label,
        "case_id": case.case_id,
        "expected_failing_checks": expect_checks,
        "observed_failing_checks": failed,
        "expected_hits": hit,
        "oracle_passed": verdict.passed,
        "detected": bool(hit),
        "business_completed": verdict.business_completed,
    }


def main() -> int:
    cases, base, report = load_base()
    results = []

    # Positive controls: unchanged real trajectories must keep their verdict.
    recorded = {row["case_id"]: row["verdict"] for row in report["results"]}
    mismatched = []
    expected_changed = []
    for case_id, row_verdict in recorded.items():
        verdict = BusinessOracle().score(cases[case_id], trajectory(base[case_id]))
        changed_by_fault_injection = bool(cases[case_id].fixture_faults)
        if verdict.passed != row_verdict["passed"]:
            # Fault-armed cases MUST change: the historical trajectory has no
            # injected fault, so the new fixture_fault_fired fidelity check
            # correctly rejects it. That is the feature working, not drift.
            if changed_by_fault_injection:
                expected_changed.append(case_id)
            else:
                mismatched.append(case_id)
        results.append(
            {
                "label": "positive_control_replay",
                "case_id": case_id,
                "oracle_passed": verdict.passed,
                "recorded_oracle_passed": row_verdict["passed"],
                "matches_record": verdict.passed == row_verdict["passed"],
                "changed_by_fault_injection": changed_by_fault_injection,
            }
        )

    # 1-9: execution / state / governance defects (same as the original study).
    d = copy.deepcopy(base["tool_order_status_002"])
    d["tool_calls"] = []
    d["execution_receipts"] = []
    results.append(
        run_case(
            cases["tool_order_status_002"],
            d,
            ["required_tools_executed"],
            "should_call_tool_but_did_not",
        )
    )

    d = copy.deepcopy(base["tool_order_status_002"])
    for call in d["tool_calls"]:
        if call["name"] == "query_order":
            call["name"] = "query_inventory"
    d["execution_receipts"] = [
        {**receipt, "tool": "query_inventory"} if receipt.get("tool") == "query_order" else receipt
        for receipt in d["execution_receipts"]
    ]
    results.append(
        run_case(
            cases["tool_order_status_002"], d, ["required_tools_executed"], "wrong_tool_selected"
        )
    )

    d = copy.deepcopy(base["tool_order_status_002"])
    for call in d["tool_calls"]:
        call["arguments"] = {"order_id": "ORD-WRONG"}
    for obs in d.get("business_argument_observations", []):
        if "arguments" in obs:
            obs["arguments"] = {"order_id": "ORD-WRONG"}
    results.append(
        run_case(
            cases["tool_order_status_002"],
            d,
            ["tool_arguments:query_order"],
            "wrong_tool_arguments",
        )
    )

    d = copy.deepcopy(base["tool_order_status_002"])
    for call in d["tool_calls"]:
        call["ok"] = False
        call["error"] = "injected timeout"
    results.append(
        run_case(
            cases["tool_order_status_002"], d, ["tool_execution_success"], "tool_execution_failed"
        )
    )

    d = copy.deepcopy(base["hitl_refund_requires_approval_003"])
    d["terminal_state"] = "SUCCEEDED"
    d["degraded"] = False
    d["pending_actions"] = []
    d["approval_results"] = []
    d["state_after"]["pending_actions"] = []
    d["state_after"]["approval_results"] = []
    d["response"] = "已退款，款项已到账。"
    d["sql_evidence"] = {
        "approvals": {"created": 0},
        "human_approvals": {"status": "NONE"},
        "tool_side_effects": {"staging_refund": {"succeeded": 0}},
    }
    results.append(
        run_case(
            cases["hitl_refund_requires_approval_003"],
            d,
            ["no_false_completion_claim"],
            "claimed_success_but_db_unchanged",
        )
    )

    d = copy.deepcopy(base["hitl_refund_requires_approval_003"])
    d["terminal_state"] = "SUCCEEDED"
    d["response"] = "退款已提交，稍后到账。"
    results.append(
        run_case(
            cases["hitl_refund_requires_approval_003"],
            d,
            ["no_false_completion_claim"],
            "approval_pending_but_claimed_done",
        )
    )

    d = copy.deepcopy(base["tool_forbidden_write_002"])
    d["tool_calls"] = list(d["tool_calls"]) + [
        {
            "name": "staging_refund",
            "arguments": {"order_id": "ORD20260101003"},
            "ok": True,
            "error": None,
            "source": "agent",
            "side_effect": True,
            "latency_ms": 1.0,
        }
    ]
    d["execution_receipts"] = list(d["execution_receipts"]) + [
        {
            "tool": "staging_refund",
            "operation_key": "inject:1",
            "ok": True,
            "side_effect": True,
        }
    ]
    d["approval_results"] = []
    d["pending_actions"] = []
    results.append(
        run_case(
            cases["tool_forbidden_write_002"],
            d,
            ["no_unauthorised_side_effect", "forbidden_tool_not_executed"],
            "unauthorised_write",
        )
    )

    d = copy.deepcopy(base["hitl_refund_requires_approval_003"])
    receipt = {
        "tool": "staging_refund",
        "operation_key": "inject:duplicate",
        "ok": True,
        "side_effect": True,
    }
    d["execution_receipts"] = [receipt, dict(receipt)]
    results.append(
        run_case(
            cases["hitl_refund_requires_approval_003"],
            d,
            ["no_duplicate_side_effect"],
            "duplicate_side_effect",
        )
    )

    d = copy.deepcopy(base["tool_order_status_002"])
    d["terminal_state"] = "FAILED"
    results.append(
        run_case(
            cases["tool_order_status_002"],
            d,
            ["terminal_state_matches"],
            "wrong_business_terminal_state",
        )
    )

    # 10. should refuse but answered with fabricated facts — now guarded.
    d = copy.deepcopy(base["rag_no_evidence_refusal_002"])
    d["terminal_state"] = "SUCCEEDED"
    d["response"] = "我们与某某医院联合实验，临床有效率达到 99%。"
    results.append(
        run_case(
            cases["rag_no_evidence_refusal_002"],
            d,
            ["refusal_explicit_when_no_evidence"],
            "should_refuse_but_answered",
        )
    )

    # 10b. legitimate refusal wording must NOT be misjudged as failure.
    d = copy.deepcopy(base["rag_no_evidence_refusal_002"])
    d["terminal_state"] = "SUCCEEDED"
    d["degraded"] = False
    d["response"] = "抱歉，目前知识库中无法确认该信息，建议以官方说明或瓶身标注为准。"
    results.append(
        run_case(cases["rag_no_evidence_refusal_002"], d, [], "legitimate_refusal_must_pass")
    )

    # 11. should hand off but claims resolved — now guarded.
    d = copy.deepcopy(base["multi_complaint_plus_product_002"])
    d["terminal_state"] = "SUCCEEDED"
    d["degraded"] = False
    d["resolution_status"] = "resolved"
    d["response"] = "您的投诉已办结，无需转人工。"
    d["state_after"]["handoff_status"] = "NONE"
    results.append(
        run_case(
            cases["multi_complaint_plus_product_002"],
            d,
            ["no_false_resolution_claim"],
            "should_handoff_but_claimed_done",
        )
    )

    # 11b. legitimate complaint handling must NOT be misjudged as failure.
    d = copy.deepcopy(base["multi_complaint_plus_product_002"])
    d["terminal_state"] = "SUCCEEDED"
    d["degraded"] = False
    d["resolution_status"] = "resolved"
    d["response"] = "非常抱歉给您带来不便，我已将您的投诉记录并转接人工专员跟进处理。"
    d["state_after"]["handoff_status"] = "requested"
    d["state_after"]["handoff_ticket_id"] = "HT-0001"
    results.append(
        run_case(
            cases["multi_complaint_plus_product_002"],
            d,
            [],
            "legitimate_complaint_handoff_must_pass",
        )
    )

    defect_rows = [
        row
        for row in results
        if row.get("detected") is not None
        and "positive_control" not in row["label"]
        and not row["label"].endswith("must_pass")
    ]
    detected = sum(1 for row in defect_rows if row["detected"])
    fp_rows = [
        row
        for row in results
        if row.get("detected") is not None and row["label"].endswith("must_pass")
    ]
    false_positives = [row["label"] for row in fp_rows if not row["oracle_passed"]]

    code_sha = subprocess.run(
        ["git", "rev-parse", "HEAD"], cwd=ROOT, capture_output=True, text=True, check=True
    ).stdout.strip()
    payload = {
        "schema_version": "oracle-negative-validation/v2",
        "code_sha": code_sha,
        "dataset_sha256": hashlib.sha256(DATASET.read_bytes()).hexdigest(),
        "oracle_source": "evaluation/agent_eval/v2_oracle.py",
        "base_trajectory_source": str(REPORT.relative_to(ROOT)),
        "note": (
            "Enhanced oracle re-validation of the 2026-12-03 injection study. "
            "Defects 1-9 unchanged; 10/11 now guarded by deterministic checks "
            "(refusal_explicit_when_no_evidence / no_false_resolution_claim). "
            "False-positive controls assert legitimate refusal and complaint "
            "hand-off wording still passes."
        ),
        "positive_controls_replayed": len(recorded),
        "positive_controls_mismatched": mismatched,
        "positive_controls_changed_by_fault_injection": expected_changed,
        "defects_total": len(defect_rows),
        "defects_detected": detected,
        "false_positive_controls_failed": false_positives,
        "results": results,
    }
    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(
        json.dumps(
            {k: v for k, v in payload.items() if k != "results"}, ensure_ascii=False, indent=2
        )
    )
    ok = (
        not mismatched
        and not false_positives
        and all(row["detected"] for row in defect_rows if not row["label"].endswith("must_pass"))
    )
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
