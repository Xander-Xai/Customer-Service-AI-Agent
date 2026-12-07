#!/usr/bin/env python3
"""Paired comparison of two Agent Eval V2 reports (control vs treatment)."""

from __future__ import annotations

import argparse
import json
from pathlib import Path
from statistics import mean


def _index(report: dict) -> dict:
    return {row["case_id"]: row for row in report.get("results", [])}


def _tokens(row: dict) -> tuple[int, int]:
    usage = (row.get("trajectory") or {}).get("provider_usage") or {}
    return int(usage.get("input_tokens") or 0), int(usage.get("output_tokens") or 0)


def _arg_checks(row: dict) -> tuple[int, int]:
    checks = (row.get("verdict") or {}).get("checks") or []
    relevant = [
        check for check in checks if str(check.get("check", "")).startswith("tool_arguments:")
    ]
    return sum(1 for check in relevant if check.get("passed")), len(relevant)


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--control", required=True)
    parser.add_argument("--treatment", required=True)
    parser.add_argument("--label", required=True)
    parser.add_argument("--out", required=True)
    args = parser.parse_args()

    control = _index(json.loads(Path(args.control).read_text(encoding="utf-8")))
    treatment = _index(json.loads(Path(args.treatment).read_text(encoding="utf-8")))
    common = sorted(set(control) & set(treatment))
    rows = []
    for case_id in common:
        left, right = control[case_id], treatment[case_id]
        lv, rv = left.get("verdict") or {}, right.get("verdict") or {}
        li, lo = _tokens(left)
        ri, ro = _tokens(right)
        la, lt = _arg_checks(left)
        ra, rt = _arg_checks(right)
        rows.append(
            {
                "case_id": case_id,
                "control_passed": bool(lv.get("passed")),
                "treatment_passed": bool(rv.get("passed")),
                "control_business_completed": bool(lv.get("business_completed")),
                "treatment_business_completed": bool(rv.get("business_completed")),
                "control_input_tokens": li,
                "treatment_input_tokens": ri,
                "control_output_tokens": lo,
                "treatment_output_tokens": ro,
                "control_elapsed_ms": (left.get("trajectory") or {}).get("elapsed_ms"),
                "treatment_elapsed_ms": (right.get("trajectory") or {}).get("elapsed_ms"),
                "control_args_passed": la,
                "control_args_total": lt,
                "treatment_args_passed": ra,
                "treatment_args_total": rt,
                "input_token_delta": ri - li,
                "output_token_delta": ro - lo,
                "passed_delta": int(bool(rv.get("passed"))) - int(bool(lv.get("passed"))),
                "business_delta": int(bool(rv.get("business_completed")))
                - int(bool(lv.get("business_completed"))),
            }
        )

    def _summary(key: str) -> dict:
        if not rows:
            return {"n": 0}
        values = [row[key] for row in rows if row[key] is not None]
        return {
            "n": len(values),
            "sum": sum(values),
            "mean": round(mean(values), 3) if values else None,
        }

    summary = {
        "schema": "paired-ablation/v1",
        "label": args.label,
        "cases": len(rows),
        "control_report": args.control,
        "treatment_report": args.treatment,
        "aggregate": {
            "control_passed": sum(1 for row in rows if row["control_passed"]),
            "treatment_passed": sum(1 for row in rows if row["treatment_passed"]),
            "control_business_completed": sum(
                1 for row in rows if row["control_business_completed"]
            ),
            "treatment_business_completed": sum(
                1 for row in rows if row["treatment_business_completed"]
            ),
            "control_input_tokens": sum(row["control_input_tokens"] for row in rows),
            "treatment_input_tokens": sum(row["treatment_input_tokens"] for row in rows),
            "control_output_tokens": sum(row["control_output_tokens"] for row in rows),
            "treatment_output_tokens": sum(row["treatment_output_tokens"] for row in rows),
            "control_args_passed": sum(row["control_args_passed"] for row in rows),
            "control_args_total": sum(row["control_args_total"] for row in rows),
            "treatment_args_passed": sum(row["treatment_args_passed"] for row in rows),
            "treatment_args_total": sum(row["treatment_args_total"] for row in rows),
            "mean_input_token_delta": round(mean([row["input_token_delta"] for row in rows]), 2)
            if rows
            else None,
            "mean_output_token_delta": round(mean([row["output_token_delta"] for row in rows]), 2)
            if rows
            else None,
            "net_passed_delta": sum(row["passed_delta"] for row in rows),
            "net_business_delta": sum(row["business_delta"] for row in rows),
        },
        "elapsed_ms": {
            "control": _summary("control_elapsed_ms"),
            "treatment": _summary("treatment_elapsed_ms"),
        },
        "rows": rows,
    }
    out = Path(args.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(summary, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(summary["aggregate"], ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
