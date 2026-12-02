#!/usr/bin/env python3
"""Offline replay of a recorded Agent Eval V2 artifact.

Why this exists
---------------
A real-provider eval is expensive and non-deterministic. When only the
*scoring* changes (for example, separating ``business_completed`` from
``passed``), the honest first step is to replay the recorded trajectories
through the current Oracle. That proves the scoring change against the same
evidence without spending another provider call.

This tool never calls a model, a database, or the network. It reads
``report.json`` (``results[*].trajectory``), rebuilds each trajectory and
re-scores it with the current :class:`BusinessOracle`.

Usage::

    python3 scripts/replay_agent_eval_v2.py \
        artifacts/eval/agent-eval-v2/frozen-50-final-20261201/report.json

Exit code is 0 when the replay ran; it does not assert that the scores match
the recorded verdicts, because the point is to show the difference.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any

_PROJECT_ROOT = Path(__file__).resolve().parents[1]
if str(_PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(_PROJECT_ROOT))

from evaluation.agent_eval.v2_cases import load_v2_dataset  # noqa: E402
from evaluation.agent_eval.v2_oracle import BusinessOracle  # noqa: E402
from evaluation.agent_eval.v2_trajectory import Trajectory  # noqa: E402
from scripts.evaluate_agent_v2 import _outcome_diagnostics  # noqa: E402


def replay(report: dict[str, Any], dataset_path: Path) -> dict[str, Any]:
    cases = {case.case_id: case for case in load_v2_dataset(dataset_path).cases}
    oracle = BusinessOracle()
    results: list[tuple[Any, Trajectory, Any]] = []
    changes: list[dict[str, Any]] = []
    missing_cases: list[str] = []

    for row in report.get("results") or ():
        case_id = str(row.get("case_id") or "")
        case = cases.get(case_id)
        if case is None:
            missing_cases.append(case_id)
            continue
        trajectory = Trajectory.from_dict(row["trajectory"])
        recorded = row.get("verdict") or {}
        verdict = oracle.score(case, trajectory)
        results.append((case, trajectory, verdict))

        changed = {
            "passed": bool(recorded.get("passed")) != verdict.passed,
            "business_completed": bool(recorded.get("business_completed"))
            != verdict.business_completed,
            "approval_reached": bool(recorded.get("approval_reached")) != verdict.approval_reached,
        }
        if any(changed.values()):
            changes.append(
                {
                    "case_id": case_id,
                    "expected_business_outcome": case.expected_business_outcome,
                    "expected_approval": case.expected_approval,
                    "recorded": {
                        "passed": bool(recorded.get("passed")),
                        "business_completed": bool(recorded.get("business_completed")),
                        "approval_reached": bool(recorded.get("approval_reached")),
                    },
                    "replayed": {
                        "passed": verdict.passed,
                        "business_completed": verdict.business_completed,
                        "approval_reached": verdict.approval_reached,
                    },
                    "failed_checks": [check.check for check in verdict.failed_checks],
                    "changed": changed,
                }
            )

    return {
        "source_report": {
            "code_sha": report.get("code_sha"),
            "git_dirty": report.get("git_dirty"),
            "dataset_hash": report.get("dataset_hash"),
            "status": report.get("status"),
            "cases_executed": report.get("cases_executed"),
        },
        "replay": _outcome_diagnostics(results),
        "changed_verdicts": changes,
        "missing_cases": missing_cases,
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Replay a recorded Agent Eval V2 report offline.")
    parser.add_argument("report", type=Path, help="path to a report.json")
    parser.add_argument(
        "--dataset",
        type=Path,
        default=_PROJECT_ROOT / "tests" / "eval" / "agent_cases_v2.jsonl",
    )
    parser.add_argument("--out", type=Path, default=None, help="write JSON here instead of stdout")
    args = parser.parse_args(argv)

    report = json.loads(args.report.read_text(encoding="utf-8"))
    summary = replay(report, args.dataset)
    text = json.dumps(summary, ensure_ascii=False, indent=2)
    if args.out is not None:
        args.out.parent.mkdir(parents=True, exist_ok=True)
        args.out.write_text(text + "\n", encoding="utf-8")
        print(f"replay -> {args.out}")
    else:
        print(text)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
