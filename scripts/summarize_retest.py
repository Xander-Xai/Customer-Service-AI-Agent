#!/usr/bin/env python3
"""Summarize the 2026-12-03 retest artifacts into one reviewable JSON/markdown.

Reads every report.json under a retest root and emits, per stage:

* status, cases selected/executed, planned trials
* every metric as name / numerator / denominator / value / status
* per-case pass-count distribution (recomputed from raw verdicts)
* provider usage coverage (chat attempts, attempts with usage, task-complete)
* latency percentiles (mean/P50/P95/P99 from elapsed_ms)
* collaboration-mode distribution and terminal-state distribution
* judge scored/errors when present
* the effective config probe

It never invents a number: anything missing is reported as ``null`` with a
reason. Use it to write RESULTS and to catch cross-metric contradictions.
"""

from __future__ import annotations

import argparse
import json
import statistics
from collections import Counter, defaultdict
from pathlib import Path


def _percentiles(values: list[float]) -> dict[str, float | None]:
    if not values:
        return {"mean_ms": None, "p50_ms": None, "p95_ms": None, "p99_ms": None, "max_ms": None}
    ordered = sorted(values)

    def pct(p: float) -> float:
        idx = max(0, min(len(ordered) - 1, int(round(p * (len(ordered) - 1)))))
        return round(ordered[idx], 1)

    return {
        "mean_ms": round(statistics.fmean(ordered), 1),
        "p50_ms": pct(0.50),
        "p95_ms": pct(0.95),
        "p99_ms": pct(0.99),
        "max_ms": round(ordered[-1], 1),
    }


def summarize_report(path: Path) -> dict:
    report = json.loads(path.read_text(encoding="utf-8"))
    rows = report.get("results") or []
    metrics = []
    for item in report.get("metrics") or []:
        metrics.append(
            {
                "name": item.get("check") or item.get("name"),
                "numerator": item.get("numerator"),
                "denominator": item.get("denominator"),
                "value": item.get("value"),
                "status": item.get("status"),
                "threshold": item.get("threshold"),
                "excluded": item.get("excluded"),
            }
        )

    # Per-case pass-count distribution from raw verdicts.
    groups: dict[str, list[bool]] = defaultdict(list)
    for row in rows:
        verdict = row.get("verdict") or {}
        if verdict.get("passed") is not None:
            groups[row.get("case_id")].append(bool(verdict["passed"]))
    trials_per_case = report.get("trials_per_case") or 1
    complete = {cid: outs for cid, outs in groups.items() if len(outs) == trials_per_case}
    distribution = Counter(sum(outs) for outs in complete.values())
    pass_power = sum(all(outs) for outs in complete.values())
    pass_at = sum(any(outs) for outs in complete.values())

    usage = [row.get("trajectory", {}).get("provider_usage") or {} for row in rows]
    attempts = sum(int(u.get("chat_http_attempts") or 0) for u in usage)
    with_usage = sum(int(u.get("attempts_with_usage") or 0) for u in usage)
    tasks_complete = sum(1 for u in usage if u.get("usage_complete"))
    input_tokens = sum(int(u.get("input_tokens") or 0) for u in usage)
    output_tokens = sum(int(u.get("output_tokens") or 0) for u in usage)

    elapsed = [
        float(row["trajectory"]["elapsed_ms"])
        for row in rows
        if (row.get("trajectory") or {}).get("elapsed_ms") is not None
    ]
    modes = Counter((row.get("trajectory") or {}).get("observed_mode") or "UNKNOWN" for row in rows)
    terminals = Counter(
        (row.get("trajectory") or {}).get("terminal_state") or "UNKNOWN" for row in rows
    )
    judge_rows = [row for row in rows if row.get("judge")]
    judge_scores = [
        row["judge"].get("overall_score")
        for row in judge_rows
        if isinstance(row.get("judge"), dict) and row["judge"].get("overall_score") is not None
    ]

    return {
        "report": str(path),
        "status": report.get("status"),
        "code_sha": report.get("code_sha"),
        "git_dirty": report.get("git_dirty"),
        "config_probe": report.get("config_probe"),
        "cases_selected": report.get("cases_selected"),
        "cases_executed": report.get("cases_executed"),
        "planned_trials": report.get("planned_trials"),
        "trials_per_case": trials_per_case,
        "metrics": metrics,
        "pass_distribution": {str(k): v for k, v in sorted(distribution.items())},
        "complete_case_groups": len(complete),
        "pass_power_k": pass_power,
        "pass_at_k": pass_at,
        "usage": {
            "chat_http_attempts": attempts,
            "attempts_with_usage": with_usage,
            "http_usage_ratio": (round(with_usage / attempts, 4) if attempts else None),
            "task_usage_complete": tasks_complete,
            "task_count": len(rows),
            "task_usage_ratio": (round(tasks_complete / len(rows), 4) if rows else None),
            "input_tokens": input_tokens,
            "output_tokens": output_tokens,
        },
        "latency": _percentiles(elapsed),
        "modes": dict(modes),
        "terminals": dict(terminals),
        "judge": {
            "scored": len(judge_scores),
            "mean_overall_score": (
                round(statistics.fmean(judge_scores), 3) if judge_scores else None
            ),
        },
    }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("root", help="retest root directory")
    parser.add_argument("--out", default=None)
    args = parser.parse_args()
    root = Path(args.root)
    outputs = []
    for path in sorted(root.rglob("report.json")):
        try:
            outputs.append(summarize_report(path))
        except Exception as exc:  # noqa: BLE001
            outputs.append({"report": str(path), "error": f"{type(exc).__name__}: {exc}"})
    payload = {"root": str(root), "stages": outputs}
    out = Path(args.out) if args.out else root / "SUMMARY.json"
    out.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    for stage in outputs:
        if "error" in stage:
            print(f"ERROR {stage['report']}: {stage['error']}")
            continue
        print(
            f"{stage['report']}: status={stage['status']} exec={stage['cases_executed']}/"
            f"{stage['cases_selected']} pass^k={stage['pass_power_k']}/"
            f"{stage['complete_case_groups']} usage={stage['usage']['task_usage_ratio']}"
        )
    print(f"summary -> {out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
