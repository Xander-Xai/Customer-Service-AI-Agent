#!/usr/bin/env python3
"""Pair two evaluation reports by case_id (A/B and fast-path experiments).

Reports only pairs present in both runs; a pair is an *effective mechanism
difference* only when the observed collaboration mode differs (A/B) — latency
and quality are still reported for every pair so a "no difference" outcome is
visible rather than hidden. Fast-path pairs are keyed on the config probe.
"""

from __future__ import annotations

import argparse
import json
import statistics
from pathlib import Path


def _load(path: Path) -> dict[str, dict]:
    report = json.loads(path.read_text(encoding="utf-8"))
    rows = {}
    for row in report.get("results") or []:
        rows[row["case_id"]] = row
    return rows


def _facts(row: dict) -> dict:
    trajectory = row.get("trajectory") or {}
    verdict = row.get("verdict") or {}
    return {
        "mode": trajectory.get("observed_mode"),
        "passed": bool(verdict.get("passed")),
        "business_completed": bool(verdict.get("business_completed")),
        "elapsed_ms": trajectory.get("elapsed_ms"),
        "tools": len(trajectory.get("tool_calls") or ()),
        "degraded": bool(trajectory.get("degraded")),
        "terminal": trajectory.get("terminal_state"),
    }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("a", help="report A (json)")
    parser.add_argument("b", help="report B (json)")
    parser.add_argument("--out", default=None)
    args = parser.parse_args()
    a = _load(Path(args.a))
    b = _load(Path(args.b))
    common = sorted(set(a) & set(b))

    pairs = []
    for case_id in common:
        fa, fb = _facts(a[case_id]), _facts(b[case_id])
        pairs.append(
            {
                "case_id": case_id,
                "mode_a": fa["mode"],
                "mode_b": fb["mode"],
                "effective_mode_difference": fa["mode"] != fb["mode"],
                "passed_a": fa["passed"],
                "passed_b": fb["passed"],
                "business_a": fa["business_completed"],
                "business_b": fb["business_completed"],
                "elapsed_a_ms": fa["elapsed_ms"],
                "elapsed_b_ms": fb["elapsed_ms"],
                "tools_a": fa["tools"],
                "tools_b": fb["tools"],
                "degraded_a": fa["degraded"],
                "degraded_b": fb["degraded"],
            }
        )

    def mean(values: list[float]) -> float | None:
        present = [v for v in values if v is not None]
        return round(statistics.fmean(present), 1) if present else None

    effective = [p for p in pairs if p["effective_mode_difference"]]
    summary = {
        "a": str(args.a),
        "b": str(args.b),
        "paired_cases": len(pairs),
        "effective_mode_differences": len(effective),
        "identical_mode_pairs": len(pairs) - len(effective),
        "passed": {
            "a": sum(p["passed_a"] for p in pairs),
            "b": sum(p["passed_b"] for p in pairs),
        },
        "business_completed": {
            "a": sum(p["business_a"] for p in pairs),
            "b": sum(p["business_b"] for p in pairs),
        },
        "mean_elapsed_ms": {
            "a": mean([p["elapsed_a_ms"] for p in pairs]),
            "b": mean([p["elapsed_b_ms"] for p in pairs]),
        },
        "mean_tools": {
            "a": mean([p["tools_a"] for p in pairs]),
            "b": mean([p["tools_b"] for p in pairs]),
        },
        "effective_pairs": effective,
        "note": (
            "Only pairs with a different observed mode are evidence of the "
            "collaboration mechanism; identical-mode pairs measure the same path twice."
        ),
    }
    out = Path(args.out) if args.out else None
    if out:
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(json.dumps(summary, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(
        json.dumps(
            {k: v for k, v in summary.items() if k != "effective_pairs"},
            ensure_ascii=False,
            indent=2,
        )
    )
    print(f"effective pairs: {len(effective)}/{len(pairs)}")
    for p in effective:
        print(json.dumps(p, ensure_ascii=False))
    if out:
        print(f"evidence -> {out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
