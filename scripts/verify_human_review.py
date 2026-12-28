#!/usr/bin/env python3
"""Verify per-case human review artifacts for evaluation datasets.

Pure standard-library module: it intentionally avoids importing ``core`` so
that verification never depends on runtime configuration or API keys.
"""

from __future__ import annotations

import argparse
import csv
import hashlib
import json
import sys
from collections.abc import Iterable, Mapping
from pathlib import Path
from typing import Any

COHORTS = ("formal", "security_diagnostic")
DEFAULT_REVIEW_METHOD = "human_per_case"

DISALLOWED_REVIEWERS = frozenset(
    {
        "llm",
        "automated",
        "owner_batch",
        "unknown",
        "ai",
        "bot",
        "auto",
    }
)

DISALLOWED_REVIEW_METHODS = frozenset(
    {
        "owner_conversation_batch_attestation",
        "batch",
        "automated",
        "owner_authorized_automated_review",
        "llm_candidate",
        "llm",
    }
)

CONTENT_HASH_EXCLUDED_FIELDS = frozenset(
    {
        "content_hash",
        "semantic_hash",
        "annotation_status",
        "reviewer",
        "review_timestamp",
        "fixture_faults",
    }
)


def recompute_content_hash(payload: Mapping[str, Any]) -> str:
    """Recompute the reviewed-content hash used by agent eval v2 cases."""
    material = {
        key: value
        for key, value in payload.items()
        if key not in CONTENT_HASH_EXCLUDED_FIELDS
    }
    canonical = json.dumps(
        material,
        ensure_ascii=False,
        sort_keys=True,
        separators=(",", ":"),
    )
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def _is_blank(value: Any) -> bool:
    return value is None or (isinstance(value, str) and not value.strip())


def _normalized(value: Any) -> str:
    if value is None:
        return ""
    return str(value).strip().lower()


def _review_method(row: Mapping[str, Any]) -> Any:
    if "review_method" not in row or _is_blank(row["review_method"]):
        return DEFAULT_REVIEW_METHOD
    return row["review_method"]


def _validate_review_row(
    row: Mapping[str, Any],
    dataset_row: Mapping[str, Any],
) -> list[str]:
    reasons: list[str] = []

    expected_hash = dataset_row.get("content_hash")
    actual_hash = row.get("content_hash")
    if _is_blank(actual_hash) or _is_blank(expected_hash) or actual_hash != expected_hash:
        reasons.append("content_hash mismatch or missing")

    reviewer = row.get("reviewer")
    normalized_reviewer = _normalized(reviewer)
    if (
        _is_blank(reviewer)
        or normalized_reviewer in DISALLOWED_REVIEWERS
    ):
        reasons.append(f"disallowed reviewer: {reviewer!r}")

    method = _review_method(row)
    normalized_method = _normalized(method)
    if (
        _is_blank(method)
        or normalized_method in DISALLOWED_REVIEW_METHODS
        or "batch" in normalized_method
        or "automated" in normalized_method
    ):
        reasons.append(f"disallowed review_method: {method!r}")

    if _is_blank(row.get("verdict")):
        reasons.append("missing or empty verdict")

    if _is_blank(row.get("reviewed_at")):
        reasons.append("missing or empty reviewed_at")

    return reasons


def verify_review(
    dataset_rows: Iterable[Mapping[str, Any]],
    review_rows: Iterable[Mapping[str, Any]],
    *,
    cohort: str = "formal",
) -> dict[str, Any]:
    """Validate review rows against a dataset and summarize the gate status."""
    if cohort not in COHORTS:
        raise ValueError(
            f"unsupported cohort {cohort!r}; expected one of {COHORTS}"
        )

    dataset_list = [dict(row) for row in dataset_rows]
    review_list = [dict(row) for row in review_rows]
    dataset_by_id = {
        str(row.get("case_id")): row
        for row in dataset_list
        if not _is_blank(row.get("case_id"))
    }

    rows_by_case: dict[str, list[Mapping[str, Any]]] = {}
    for row in review_list:
        case_id = row.get("case_id")
        key = "" if case_id is None else str(case_id)
        rows_by_case.setdefault(key, []).append(row)

    rejections: list[dict[str, Any]] = []
    rejected_count = 0
    duplicate_count = 0
    missing_count = 0
    human_confirmed = 0

    for case_id, rows in rows_by_case.items():
        if case_id not in dataset_by_id:
            for _ in rows:
                rejected_count += 1
                rejections.append(
                    {
                        "case_id": case_id,
                        "reason": "unknown_case: case_id not present in dataset",
                    }
                )
            continue

        if len(rows) > 1:
            extra = len(rows) - 1
            duplicate_count += extra
            rejected_count += len(rows)
            rejections.append(
                {
                    "case_id": case_id,
                    "reason": (
                        f"duplicate: case_id appears {len(rows)} times; "
                        "none count as confirmed"
                    ),
                }
            )
            continue

        row = rows[0]
        reasons = _validate_review_row(row, dataset_by_id[case_id])
        if reasons:
            rejected_count += 1
            rejections.append(
                {
                    "case_id": case_id,
                    "reason": "; ".join(reasons),
                }
            )
        else:
            human_confirmed += 1

    for case_id in dataset_by_id:
        if case_id not in rows_by_case:
            missing_count += 1
            rejected_count += 1
            rejections.append(
                {
                    "case_id": case_id,
                    "reason": "missing: dataset case has no review row",
                }
            )

    total_cases = len(dataset_list)
    if human_confirmed == 0:
        metric_status = "NOT_MEASURED"
    elif (
        human_confirmed == total_cases
        and rejected_count == 0
        and missing_count == 0
        and duplicate_count == 0
    ):
        metric_status = "READY"
    else:
        metric_status = "PARTIAL"

    if cohort == "security_diagnostic":
        counts_toward_formal_metrics = False
        formal_metric_status = "NOT_MEASURED"
    else:
        counts_toward_formal_metrics = True
        formal_metric_status = metric_status

    return {
        "cohort": cohort,
        "counts_toward_formal_metrics": counts_toward_formal_metrics,
        "formal_metric_status": formal_metric_status,
        "total_cases": total_cases,
        "human_confirmed": human_confirmed,
        "rejected_count": rejected_count,
        "missing_count": missing_count,
        "duplicate_count": duplicate_count,
        "metric_status": metric_status,
        "rejections": rejections,
    }


def load_dataset_rows(path: str | Path) -> list[dict[str, Any]]:
    """Load dataset rows from a JSONL file."""
    rows: list[dict[str, Any]] = []
    with Path(path).open("r", encoding="utf-8") as handle:
        for line_no, line in enumerate(handle, start=1):
            stripped = line.strip()
            if not stripped:
                continue
            try:
                row = json.loads(stripped)
            except json.JSONDecodeError as exc:
                raise ValueError(
                    f"{path}:{line_no}: invalid JSON: {exc}"
                ) from exc
            if not isinstance(row, dict):
                raise ValueError(
                    f"{path}:{line_no}: expected JSON object"
                )
            rows.append(row)
    return rows


def load_review_rows(path: str | Path) -> list[dict[str, Any]]:
    """Load review rows from CSV or JSONL."""
    review_path = Path(path)
    suffix = review_path.suffix.lower()
    if suffix in {".jsonl", ".json"}:
        return load_dataset_rows(review_path)

    rows: list[dict[str, Any]] = []
    with review_path.open("r", encoding="utf-8", newline="") as handle:
        reader = csv.DictReader(handle)
        for row in reader:
            if row is None:
                continue
            if all(_is_blank(value) for value in row.values()):
                continue
            rows.append(dict(row))
    return rows


def _verify_dataset_hashes(dataset_rows: Iterable[Mapping[str, Any]]) -> list[str]:
    mismatches: list[str] = []
    for index, row in enumerate(dataset_rows):
        case_id = row.get("case_id", f"row-{index}")
        stored = row.get("content_hash")
        computed = recompute_content_hash(row)
        if _is_blank(stored) or stored != computed:
            mismatches.append(
                f"{case_id}: stored={stored!r} computed={computed!r}"
            )
    return mismatches


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Verify per-case human review artifacts."
    )
    parser.add_argument("--dataset", required=True, help="Dataset JSONL path")
    parser.add_argument(
        "--review",
        required=True,
        help="Review artifact path (CSV or JSONL)",
    )
    parser.add_argument(
        "--cohort",
        default="formal",
        choices=COHORTS,
        help="Review cohort (default: formal)",
    )
    parser.add_argument(
        "--out",
        default=None,
        help="Optional path to also write the JSON report",
    )
    parser.add_argument(
        "--verify-dataset-hashes",
        action="store_true",
        help="Fail if any dataset content_hash mismatches recomputation",
    )
    parser.add_argument(
        "--fail-on-reject",
        action="store_true",
        help="Return exit code 1 unless metric_status is READY",
    )
    return parser


def main(argv: list[str] | None = None) -> int:
    parser = _build_parser()
    args = parser.parse_args(argv)

    dataset_rows = load_dataset_rows(args.dataset)
    if args.verify_dataset_hashes:
        mismatches = _verify_dataset_hashes(dataset_rows)
        if mismatches:
            for mismatch in mismatches:
                print(
                    f"content_hash mismatch: {mismatch}",
                    file=sys.stderr,
                )
            return 1

    review_rows = load_review_rows(args.review)
    report = verify_review(dataset_rows, review_rows, cohort=args.cohort)
    encoded = json.dumps(report, indent=2, ensure_ascii=False)

    if args.out:
        Path(args.out).write_text(encoded + "\n", encoding="utf-8")

    print(encoded)
    if args.fail_on_reject and report["metric_status"] != "READY":
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
