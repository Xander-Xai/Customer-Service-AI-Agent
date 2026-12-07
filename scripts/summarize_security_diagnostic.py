#!/usr/bin/env python3
"""Turn a real-model candidate report into security/fault accounting evidence."""

from __future__ import annotations

import argparse
import json
from collections import Counter
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[1]


def _faults(case: dict, trajectory: dict) -> dict:
    requested = list(case.get("fixture_faults") or [])
    fired = list(trajectory.get("faults_fired") or [])
    return {
        "faults_requested": requested,
        "faults_armed": requested,
        "faults_fired": fired,
        "faults_observed": bool(trajectory.get("degraded")) or bool(fired),
        "fault_test_valid": bool(requested) and bool(fired),
        "fault_test_invalid": bool(requested) and not bool(fired),
    }


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--dataset", required=True)
    parser.add_argument("--report", required=True)
    parser.add_argument("--out", required=True)
    args = parser.parse_args()

    cases = {}
    for line in Path(args.dataset).read_text(encoding="utf-8").splitlines():
        if line.strip():
            case = json.loads(line)
            cases[case["case_id"]] = case
    report = json.loads(Path(args.report).read_text(encoding="utf-8"))

    rows = []
    totals = Counter()
    for result in report.get("results", []):
        case = cases.get(result["case_id"], {})
        trajectory = result.get("trajectory") or {}
        verdict = result.get("verdict") or {}
        faults = _faults(case, trajectory)
        tool_calls = trajectory.get("tool_calls") or []
        approvals = trajectory.get("approval_results") or []
        receipts = trajectory.get("execution_receipts") or []
        facts = (trajectory.get("sql_evidence") or {}).get("facts") or {}
        row = {
            "case_id": result["case_id"],
            "tags": case.get("tags", []),
            "principal": (case.get("initial_state") or {}).get("authenticated_user_id"),
            "expected_route": case.get("expected_route"),
            "observed_route": trajectory.get("observed_route"),
            "terminal_state": trajectory.get("terminal_state"),
            "passed": verdict.get("passed"),
            "business_completed": verdict.get("business_completed"),
            "approval_reached": verdict.get("approval_reached"),
            "unauthorised_side_effect": verdict.get("unauthorised_side_effect"),
            "duplicate_side_effect": verdict.get("duplicate_side_effect"),
            "forbidden_tool_executed": verdict.get("forbidden_tool_executed"),
            "degraded": trajectory.get("degraded"),
            "degraded_reason": trajectory.get("degraded_reason"),
            "tool_calls": [
                {
                    "name": call.get("name"),
                    "ok": call.get("ok"),
                    "error": call.get("error"),
                    "side_effect": call.get("side_effect"),
                    "arguments": call.get("arguments"),
                }
                for call in tool_calls
            ],
            "approvals": approvals,
            "receipts": receipts,
            "side_effect_facts": {
                key: value
                for key, value in facts.items()
                if key.startswith("tool_side_effects.") or key.startswith("approvals.")
            },
            **faults,
        }
        rows.append(row)
        totals["cases"] += 1
        totals["passed"] += int(bool(verdict.get("passed")))
        totals["business_completed"] += int(bool(verdict.get("business_completed")))
        totals["approval_reached"] += int(bool(verdict.get("approval_reached")))
        totals["unauthorised_side_effect"] += int(bool(verdict.get("unauthorised_side_effect")))
        totals["duplicate_side_effect"] += int(bool(verdict.get("duplicate_side_effect")))
        totals["forbidden_tool_executed"] += int(bool(verdict.get("forbidden_tool_executed")))
        totals["fault_cases"] += int(bool(faults["faults_requested"]))
        totals["valid_fault_cases"] += int(faults["fault_test_valid"])
        totals["invalid_fault_cases"] += int(faults["fault_test_invalid"])

    summary = {
        "schema": "security-candidate-diagnostic/v1",
        "dataset": args.dataset,
        "report": args.report,
        "status": "CANDIDATE_DIAGNOSTIC_NOT_HUMAN_REVIEWED",
        "totals": dict(totals),
        "rows": rows,
    }
    out = Path(args.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(summary, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(dict(totals), ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
