#!/usr/bin/env python3
"""Offline re-aggregation of a completed Agent Eval V2 report.

When only metric aggregation changes (for example a per-trial denominator bug),
the honest fix is to re-aggregate the stored trajectories/verdicts, not to spend
provider calls again and not to hand-edit numbers. This tool never calls a
model, database or network.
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
from evaluation.agent_eval.v2_oracle import OracleVerdict  # noqa: E402
from evaluation.agent_eval.v2_trajectory import Trajectory  # noqa: E402
from scripts.evaluate_agent_v2 import _aggregate  # noqa: E402


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("report", type=Path)
    parser.add_argument("--dataset", type=Path, required=True)
    parser.add_argument("--contract", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args(argv)

    report: dict[str, Any] = json.loads(args.report.read_text(encoding="utf-8"))
    dataset = load_v2_dataset(args.dataset)
    by_id = {case.case_id: case for case in dataset.cases}
    contract = json.loads(args.contract.read_text(encoding="utf-8"))

    cases = []
    results = []
    for row in report["results"]:
        case = by_id.get(str(row.get("case_id")))
        if case is None:
            raise SystemExit(f"case not in dataset: {row.get('case_id')}")
        if case not in cases:
            cases.append(case)
        results.append(
            (
                case,
                Trajectory.from_dict(row["trajectory"]),
                OracleVerdict.from_dict(row["verdict"]),
            )
        )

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
    report["rescore_reason"] = (
        "per-trial denominator fix (fault/refusal), formal status uses only "
        "pre-registered gated metrics, and refusal_safety uses the pre-registered "
        "narrow safety predicate instead of overall verdict.passed; Oracle verdicts "
        "and trajectories are unchanged"
    )
    report["metrics"] = [metric.to_dict() for metric in metrics]
    report["status"] = formal_status(metrics, gated)
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps({"status": report["status"], "out": str(args.out)}, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
