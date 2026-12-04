#!/usr/bin/env python3
"""Offline statistics replay & consistency checker for Agent Eval V2 reports.

Recomputes, directly from the raw per-trial verdicts in a report.json:

* per-case pass distribution (0/k, 1/k, ..., k/k) for k=trials_per_case
* trial-level pass total
* pass^k (all trials pass) and pass@k (at least one trial passes)
* zero-pass case count, at-least-one-pass case count

and asserts the internal consistency of the metric block:

* distribution sums to the number of complete case groups
* pass^k <= pass@k
* zero-pass cases == complete groups - at-least-one-pass groups
* trial pass total reconstructable from the distribution
* reported metric numerators/denominators match the recomputation
* business_success_rate numerator == number of verdicts with passed=True

Usage::

    python3 scripts/replay_eval_statistics.py artifacts/eval/final-20261203/02-stability-20x3/report.json
    python3 scripts/replay_eval_statistics.py artifacts/eval/final-20261203/*.jsonl  # partial logs too

Exit code 0 = all checks pass; 1 = inconsistency found.
"""

from __future__ import annotations

import argparse
import json
import sys
from collections import Counter, defaultdict
from pathlib import Path
from typing import Any


def _load_rows(path: Path) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    if path.suffix == ".jsonl":
        for line in path.read_text(encoding="utf-8").splitlines():
            line = line.strip()
            if line:
                rows.append(json.loads(line))
    else:
        report = json.loads(path.read_text(encoding="utf-8"))
        results = report.get("results") or []
        if not isinstance(results, list):
            raise SystemExit(f"{path}: no 'results' list found")
        rows.extend(results)
    return rows


def replay(path: Path) -> dict[str, Any]:
    rows = _load_rows(path)
    groups: dict[str, list[bool]] = defaultdict(list)
    for row in rows:
        case_id = row.get("case_id")
        verdict = row.get("verdict") or {}
        passed = verdict.get("passed")
        if case_id is None or passed is None:
            raise SystemExit(f"{path}: row without case_id/verdict.passed: {row.keys()}")
        groups[case_id].append(bool(passed))

    counts = {cid: len(v) for cid, v in groups.items()}
    trials_seen = {tuple(sorted(counts.values()))}
    if len(trials_seen) > 1:
        print(f"WARN {path}: uneven trials per case: {sorted(set(counts.values()))}")
    trials_per_case = max(counts.values())

    complete = {cid: outs for cid, outs in groups.items() if len(outs) == trials_per_case}
    dist = Counter(sum(outs) for outs in complete.values())
    dist_full = {str(k): dist.get(k, 0) for k in range(trials_per_case + 1)}
    trial_total = sum(sum(outs) for outs in complete.values())
    any_pass = sum(any(outs) for outs in complete.values())
    all_pass = sum(all(outs) for outs in complete.values())

    checks: list[dict[str, Any]] = []
    ok = True

    def check(name: str, passed: bool, detail: Any = None) -> None:
        nonlocal ok
        checks.append({"check": name, "passed": passed, "detail": detail})
        if not passed:
            ok = False

    check(
        "distribution_sums_to_complete_groups",
        sum(dist_full.values()) == len(complete),
        {"distribution": dist_full, "complete_groups": len(complete)},
    )
    check(
        "pass_power_le_pass_at",
        all_pass <= any_pass <= len(complete),
        {"pass_power_k": all_pass, "pass_at_k": any_pass},
    )
    check(
        "zero_pass_cases_consistent",
        len(complete) - any_pass == dist_full.get("0", 0),
        {"zero_pass_cases": dist_full.get("0", 0), "expected": len(complete) - any_pass},
    )
    check(
        "trial_total_reconstructable",
        trial_total == sum(int(k) * v for k, v in dist_full.items()),
        {"trial_total": trial_total},
    )

    # Cross-check the reported metric block when present.
    if path.suffix != ".jsonl":
        report = json.loads(path.read_text(encoding="utf-8"))
        metric_map: dict[str, dict[str, Any]] = {}
        metrics = report.get("metrics")
        if isinstance(metrics, list):
            for item in metrics:
                name = item.get("check") or item.get("name")
                if name:
                    metric_map[name] = item
        for name, expected in (
            ("business_success_rate", trial_total),
            ("pass_at_k", any_pass),
            ("pass_power_k", all_pass),
        ):
            item = metric_map.get(name)
            if item is not None and item.get("numerator") is not None:
                check(
                    f"reported_{name}_numerator",
                    item["numerator"] == expected,
                    {"reported": item["numerator"], "recomputed": expected},
                )
        rep = report.get("diagnostics", {}).get("repeatability", {})
        if isinstance(rep, dict) and rep.get("pass_count_distribution"):
            check(
                "reported_distribution_matches",
                rep["pass_count_distribution"] == dist_full,
                {"reported": rep["pass_count_distribution"], "recomputed": dist_full},
            )

    zero_cases = sorted(cid for cid, outs in complete.items() if not any(outs))
    partial_cases = {
        cid: sum(outs) for cid, outs in complete.items() if 0 < sum(outs) < trials_per_case
    }
    return {
        "report": str(path),
        "trials_per_case": trials_per_case,
        "complete_case_groups": len(complete),
        "pass_count_distribution": dist_full,
        "trial_pass_total": trial_total,
        "pass_power_k": all_pass,
        "pass_at_k": any_pass,
        "zero_pass_cases": zero_cases,
        "partial_pass_cases": partial_cases,
        "checks": checks,
        "all_consistent": ok,
    }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("paths", nargs="+", help="report.json or report.partial.jsonl paths")
    args = parser.parse_args()
    overall_ok = True
    outputs = []
    for raw in args.paths:
        path = Path(raw)
        result = replay(path)
        outputs.append(result)
        status = "CONSISTENT" if result["all_consistent"] else "INCONSISTENT"
        print(f"{path}: {status}")
        print(json.dumps(result, ensure_ascii=False, indent=2))
        if not result["all_consistent"]:
            overall_ok = False
    if len(outputs) == 1:
        return 0 if overall_ok else 1
    return 0 if overall_ok else 1


if __name__ == "__main__":
    sys.exit(main())
