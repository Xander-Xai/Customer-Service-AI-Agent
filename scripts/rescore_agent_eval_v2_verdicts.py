#!/usr/bin/env python3
"""Re-run the Business Oracle over a completed report's recorded trajectories.

Use this when the Oracle itself was corrected (marker precision, an accepted
anchor) after a real-model run. It never calls a model, database or network:
it re-scores the **same** recorded trajectories with the **current** Oracle and
re-aggregates the metrics, preserving the original report untouched.

The output records ``rescored_from`` and a ``rescore_reason`` so a reader can
always recover the pre-fix numbers and is never told a re-score was a re-run.
"""

from __future__ import annotations

import argparse
import json
import sys
import time
from pathlib import Path
from typing import Any

_PROJECT_ROOT = Path(__file__).resolve().parents[1]
if str(_PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(_PROJECT_ROOT))

from evaluation.agent_eval.formal_contract import bind_metric_contract  # noqa: E402
from evaluation.agent_eval.v2_cases import load_v2_dataset  # noqa: E402
from evaluation.agent_eval.v2_metrics import formal_status  # noqa: E402
from evaluation.agent_eval.v2_oracle import BusinessOracle  # noqa: E402
from evaluation.agent_eval.v2_trajectory import Trajectory  # noqa: E402
from scripts.evaluate_agent_v2 import ORACLE_VERSION, _aggregate  # noqa: E402


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("report", type=Path)
    parser.add_argument("--dataset", type=Path, required=True)
    parser.add_argument("--contract", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument(
        "--reason", default="Oracle precision fix re-applied to the same recorded trajectories"
    )
    args = parser.parse_args(argv)

    report: dict[str, Any] = json.loads(args.report.read_text(encoding="utf-8"))
    dataset = load_v2_dataset(args.dataset)
    by_id = {case.case_id: case for case in dataset.cases}
    contract = json.loads(args.contract.read_text(encoding="utf-8"))
    oracle = BusinessOracle()

    cases = []
    results = []
    flips: list[dict[str, Any]] = []
    for row in report["results"]:
        case = by_id.get(str(row.get("case_id")))
        if case is None:
            raise SystemExit(f"case not in dataset: {row.get('case_id')}")
        if case not in cases:
            cases.append(case)
        trajectory = Trajectory.from_dict(row["trajectory"])
        old_passed = bool(row.get("verdict", {}).get("passed"))
        verdict = oracle.score(case, trajectory)
        if old_passed != verdict.passed:
            flips.append(
                {
                    "case_id": case.case_id,
                    "trial": row.get("trial"),
                    "passed_before": old_passed,
                    "passed_after": verdict.passed,
                    "failed_checks_after": [c.check for c in verdict.failed_checks],
                }
            )
        results.append((case, trajectory, verdict))

    metrics = _aggregate(
        cases,
        results,
        planned_trials=int(report.get("planned_trials") or len(results)),
        trials_per_case=int(report.get("trials_per_case") or 1),
        human_confirmed_only=True,
    )
    metrics = bind_metric_contract(metrics, contract)
    gated = set(contract.get("metrics") or {})
    report["rescored_from"] = str(args.report)
    report["rescored_at"] = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
    report["rescore_reason"] = args.reason
    report["formal_contract_path"] = str(args.contract)
    report["formal_contract"] = contract
    report["oracle_version"] = ORACLE_VERSION
    report["oracle_precision_flips"] = flips
    report["metrics"] = [metric.to_dict() for metric in metrics]
    report["status"] = formal_status(metrics, gated)
    report["results"] = [
        {
            "case_id": case.case_id,
            "trial": trajectory.trial,
            "verdict": verdict.to_dict(),
            "trajectory": trajectory.to_dict(),
        }
        for case, trajectory, verdict in results
    ]
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    print(
        json.dumps(
            {"status": report["status"], "flips": len(flips), "out": str(args.out)},
            ensure_ascii=False,
        )
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
