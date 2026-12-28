#!/usr/bin/env python3
"""Calibrate semantic judge verdicts against verified per-case human review.

Pure standard-library module: it reuses ``scripts.verify_human_review`` and
intentionally avoids importing ``core`` so calibration never depends on
runtime configuration or API keys. It never invents thresholds or runs LLM
calls.
"""

from __future__ import annotations

import argparse
import json
import sys
from collections.abc import Iterable, Mapping
from pathlib import Path
from typing import Any

PROJECT_ROOT = Path(__file__).resolve().parents[1]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from scripts.verify_human_review import (  # noqa: E402
    load_dataset_rows,
    load_review_rows,
    verify_review,
)


def _is_blank(value: Any) -> bool:
    return value is None or (isinstance(value, str) and not value.strip())


def _normalize_label(value: Any) -> str:
    return str(value).strip().lower()


def _validate_threshold(name: str, value: float | None, low: float, high: float) -> None:
    if value is None:
        return
    if isinstance(value, bool) or not (low <= value <= high):
        raise ValueError(f"{name} must be between {low} and {high}")


def compute_cohens_kappa(pairs: Iterable[tuple[str, str]]) -> dict[str, Any]:
    """Compute raw agreement and Cohen's kappa over paired labels."""
    pair_list = list(pairs)
    n = len(pair_list)
    if n == 0:
        return {
            "paired_count": 0,
            "agreement_rate": None,
            "cohens_kappa": None,
            "kappa_undefined_reason": "no_paired_cases",
            "confusion_matrix": {},
        }

    confusion_matrix: dict[str, dict[str, int]] = {}
    human_totals: dict[str, int] = {}
    judge_totals: dict[str, int] = {}
    matches = 0
    for human_label, judge_label in pair_list:
        row = confusion_matrix.setdefault(human_label, {})
        row[judge_label] = row.get(judge_label, 0) + 1
        human_totals[human_label] = human_totals.get(human_label, 0) + 1
        judge_totals[judge_label] = judge_totals.get(judge_label, 0) + 1
        if human_label == judge_label:
            matches += 1

    po = matches / n
    classes = set(human_totals) | set(judge_totals)
    pe = sum(human_totals.get(label, 0) * judge_totals.get(label, 0) for label in classes) / (n * n)
    if pe == 1.0:
        return {
            "paired_count": n,
            "agreement_rate": po,
            "cohens_kappa": None,
            "kappa_undefined_reason": "degenerate_single_class",
            "confusion_matrix": confusion_matrix,
        }

    kappa = (po - pe) / (1.0 - pe)
    return {
        "paired_count": n,
        "agreement_rate": po,
        "cohens_kappa": kappa,
        "kappa_undefined_reason": None,
        "confusion_matrix": confusion_matrix,
    }


def calibrate_judge(
    dataset_rows: Iterable[Mapping[str, Any]],
    human_review_rows: Iterable[Mapping[str, Any]],
    judge_rows: Iterable[Mapping[str, Any]],
    *,
    min_agreement: float | None = None,
    min_kappa: float | None = None,
    human_label_field: str = "verdict",
    judge_label_field: str = "verdict",
) -> dict[str, Any]:
    """Measure judge agreement against verified human review rows."""
    _validate_threshold("min_agreement", min_agreement, 0.0, 1.0)
    _validate_threshold("min_kappa", min_kappa, -1.0, 1.0)

    dataset_list = [dict(row) for row in dataset_rows]
    human_list = [dict(row) for row in human_review_rows]
    judge_list = [dict(row) for row in judge_rows]

    human_review_report = verify_review(dataset_list, human_list, cohort="formal")
    rejected_case_ids = {
        str(rejection.get("case_id", "")) for rejection in human_review_report["rejections"]
    }
    dataset_case_ids = {
        str(row.get("case_id")) for row in dataset_list if not _is_blank(row.get("case_id"))
    }

    human_labels: dict[str, str] = {}
    for row in human_list:
        case_id = row.get("case_id")
        if _is_blank(case_id):
            continue
        key = str(case_id)
        if key not in dataset_case_ids or key in rejected_case_ids:
            continue
        label = row.get(human_label_field)
        if _is_blank(label):
            continue
        human_labels[key] = _normalize_label(label)

    judge_rows_by_case: dict[str, list[Mapping[str, Any]]] = {}
    for row in judge_list:
        case_id = row.get("case_id")
        if _is_blank(case_id):
            continue
        judge_rows_by_case.setdefault(str(case_id), []).append(row)

    judge_labels: dict[str, str] = {}
    duplicate_judge_case_ids: set[str] = set()
    for key, rows in judge_rows_by_case.items():
        if len(rows) > 1:
            duplicate_judge_case_ids.add(key)
            continue
        label = rows[0].get(judge_label_field)
        if _is_blank(label):
            continue
        judge_labels[key] = _normalize_label(label)

    pairs: list[tuple[str, str]] = []
    missing_judge_count = 0
    duplicate_judge_count = len(duplicate_judge_case_ids)
    for case_id, human_label in human_labels.items():
        if case_id in duplicate_judge_case_ids:
            continue
        judge_label = judge_labels.get(case_id)
        if judge_label is None:
            missing_judge_count += 1
            continue
        pairs.append((human_label, judge_label))

    metrics = compute_cohens_kappa(pairs)
    excluded_human_rows = human_review_report["rejected_count"]
    paired_count = metrics["paired_count"]
    agreement_rate = metrics["agreement_rate"]
    cohens_kappa = metrics["cohens_kappa"]

    if paired_count == 0:
        status = "NOT_MEASURED"
    elif min_agreement is None or min_kappa is None or cohens_kappa is None:
        status = "DIAGNOSTIC_ONLY"
    elif (
        agreement_rate >= min_agreement
        and cohens_kappa >= min_kappa
        and excluded_human_rows == 0
        and duplicate_judge_count == 0
    ):
        status = "CALIBRATED"
    else:
        status = "DIAGNOSTIC_ONLY"

    return {
        "status": status,
        "can_promote_from_diagnostic": status == "CALIBRATED",
        "oracle_override_allowed": False,
        **metrics,
        "excluded_human_rows": excluded_human_rows,
        "missing_judge_count": missing_judge_count,
        "duplicate_judge_count": duplicate_judge_count,
        "min_agreement": min_agreement,
        "min_kappa": min_kappa,
        "human_review_status": human_review_report["metric_status"],
        "human_review_report": human_review_report,
    }


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Calibrate semantic judge verdicts against verified human review."
    )
    parser.add_argument("--dataset", required=True, help="Dataset JSONL path")
    parser.add_argument(
        "--human-review",
        required=True,
        help="Verified human review artifact path (CSV or JSONL)",
    )
    parser.add_argument(
        "--judge-scores",
        required=True,
        help="Judge verdict artifact path (CSV or JSONL)",
    )
    parser.add_argument(
        "--min-agreement",
        type=float,
        default=None,
        help="Owner-supplied minimum raw agreement threshold",
    )
    parser.add_argument(
        "--min-kappa",
        type=float,
        default=None,
        help="Owner-supplied minimum Cohen's kappa threshold",
    )
    parser.add_argument(
        "--human-label-field",
        default="verdict",
        help="Human review label field (default: verdict)",
    )
    parser.add_argument(
        "--judge-label-field",
        default="verdict",
        help="Judge label field (default: verdict)",
    )
    parser.add_argument(
        "--out",
        default=None,
        help="Optional path to also write the JSON report",
    )
    parser.add_argument(
        "--fail-uncalibrated",
        action="store_true",
        help="Return exit code 1 unless status is CALIBRATED",
    )
    return parser


def main(argv: list[str] | None = None) -> int:
    parser = _build_parser()
    args = parser.parse_args(argv)

    dataset_rows = load_dataset_rows(args.dataset)
    human_rows = load_review_rows(args.human_review)
    judge_rows = load_review_rows(args.judge_scores)
    try:
        report = calibrate_judge(
            dataset_rows,
            human_rows,
            judge_rows,
            min_agreement=args.min_agreement,
            min_kappa=args.min_kappa,
            human_label_field=args.human_label_field,
            judge_label_field=args.judge_label_field,
        )
    except ValueError as exc:
        parser.error(str(exc))
    encoded = json.dumps(report, indent=2, ensure_ascii=False)

    if args.out:
        Path(args.out).write_text(encoded + "\n", encoding="utf-8")

    print(encoded)
    if args.fail_uncalibrated and report["status"] != "CALIBRATED":
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
