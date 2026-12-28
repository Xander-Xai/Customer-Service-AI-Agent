#!/usr/bin/env python3
"""Build blank per-case human review sheets from evaluation datasets.

Pure standard-library module: it intentionally avoids importing ``core``.
Reviewer/verdict columns are always written empty; this script never
fabricates human review labels.
"""

from __future__ import annotations

import argparse
import csv
import json
from collections.abc import Iterable, Mapping
from pathlib import Path
from typing import Any

SHEET_FIELDS = (
    "case_id",
    "content_hash",
    "inputs",
    "scenario",
    "tags",
    "candidate_fields_shown",
    "candidate_expected_route",
    "candidate_expected_outcome",
    "candidate_recommended_disposition",
    "reviewer",
    "verdict",
    "reviewed_at",
    "review_method",
    "notes",
)

REVIEW_FIELDS = ("reviewer", "verdict", "reviewed_at", "review_method", "notes")


def _nested_business_purpose(row: Mapping[str, Any]) -> Mapping[str, Any]:
    nested = row.get("business_purpose_and_required_result")
    if isinstance(nested, Mapping):
        return nested
    return {}


def _first_present(*values: Any) -> Any:
    for value in values:
        if value is not None and value != "":
            return value
    return ""


def _sheet_inputs(row: Mapping[str, Any]) -> str:
    payload: dict[str, Any] = {}
    if "conversation_turns" in row and row["conversation_turns"] not in (None, ""):
        payload["conversation_turns"] = row["conversation_turns"]
    elif "user_input" in row and row["user_input"] not in (None, ""):
        payload["user_input"] = row["user_input"]

    nested = _nested_business_purpose(row)
    user_goal = _first_present(row.get("user_goal"), nested.get("user_goal"))
    if user_goal != "":
        payload["user_goal"] = user_goal

    question = row.get("exact_human_adjudication_question")
    if question not in (None, ""):
        payload["exact_human_adjudication_question"] = question

    if not payload:
        return ""
    return json.dumps(payload, ensure_ascii=False, separators=(",", ":"))


def _sheet_tags(value: Any) -> str:
    if isinstance(value, list | tuple):
        return ",".join(str(item) for item in value)
    if value is None:
        return ""
    return str(value)


def _required_text(value: Any, label: str) -> str:
    text = "" if value is None else str(value).strip()
    if not text:
        raise ValueError(f"{label} must be a non-blank string")
    return text


def _hash_lookup(hash_source_rows: Iterable[Mapping[str, Any]]) -> dict[str, str]:
    lookup: dict[str, str] = {}
    for index, source in enumerate(hash_source_rows):
        case_id = _required_text(source.get("case_id"), f"hash_source_rows[{index}].case_id")
        content_hash = _required_text(
            source.get("content_hash"),
            f"hash_source_rows[{index}].content_hash",
        )
        previous = lookup.get(case_id)
        if previous is not None and previous != content_hash:
            raise ValueError(
                f"hash source has conflicting content_hash values for case_id {case_id!r}"
            )
        lookup[case_id] = content_hash
    return lookup


def build_sheet_rows(
    dataset_rows: Iterable[Mapping[str, Any]],
    *,
    show_candidates: bool = False,
    hash_source_rows: Iterable[Mapping[str, Any]] | None = None,
) -> list[dict[str, str]]:
    """Transform dataset rows into blank reviewer sheet rows in dataset order."""
    hash_lookup = _hash_lookup(hash_source_rows) if hash_source_rows is not None else None
    rows: list[dict[str, str]] = []
    for source in dataset_rows:
        nested = _nested_business_purpose(source)
        case_id = str(source.get("case_id") or "")
        existing_content_hash = str(source.get("content_hash") or "")
        if hash_lookup is not None:
            case_id = _required_text(source.get("case_id"), "dataset row case_id")
            if case_id not in hash_lookup:
                raise ValueError(f"case_id {case_id!r} is missing from hash source")
            canonical_hash = hash_lookup[case_id]
            existing_stripped = existing_content_hash.strip()
            if existing_stripped and existing_stripped != canonical_hash:
                raise ValueError(
                    f"dataset row content_hash for case_id {case_id!r} conflicts with hash source"
                )
            existing_content_hash = canonical_hash
        sheet = {
            "case_id": case_id,
            "content_hash": existing_content_hash,
            "inputs": _sheet_inputs(source),
            "scenario": str(source.get("scenario") or ""),
            "tags": _sheet_tags(source.get("tags")),
            "candidate_fields_shown": "true" if show_candidates else "false",
            "candidate_expected_route": "",
            "candidate_expected_outcome": "",
            "candidate_recommended_disposition": "",
        }
        if show_candidates:
            sheet["candidate_expected_route"] = str(
                _first_present(
                    source.get("expected_route"),
                    source.get("current_expected_route"),
                )
                or ""
            )
            sheet["candidate_expected_outcome"] = str(
                _first_present(
                    source.get("expected_business_outcome"),
                    nested.get("expected_business_outcome"),
                )
                or ""
            )
            sheet["candidate_recommended_disposition"] = str(
                source.get("recommended_disposition") or ""
            )
        for field in REVIEW_FIELDS:
            sheet[field] = ""
        rows.append(sheet)
    return rows


def write_sheet(rows: Iterable[Mapping[str, str]], out_path: str | Path) -> None:
    """Write sheet rows as JSONL when suffix is .jsonl, otherwise CSV."""
    path = Path(out_path)
    if path.parent and not path.parent.exists():
        path.parent.mkdir(parents=True, exist_ok=True)

    row_list = [dict(row) for row in rows]
    if path.suffix.lower() == ".jsonl":
        with path.open("w", encoding="utf-8", newline="\n") as handle:
            for row in row_list:
                ordered = {field: row.get(field, "") for field in SHEET_FIELDS}
                handle.write(json.dumps(ordered, ensure_ascii=False) + "\n")
        return

    with path.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=list(SHEET_FIELDS))
        writer.writeheader()
        for row in row_list:
            writer.writerow({field: row.get(field, "") for field in SHEET_FIELDS})


def _load_dataset_rows(path: str | Path) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    with Path(path).open("r", encoding="utf-8") as handle:
        for line_no, line in enumerate(handle, start=1):
            stripped = line.strip()
            if not stripped:
                continue
            try:
                row = json.loads(stripped)
            except json.JSONDecodeError as exc:
                raise ValueError(f"{path}:{line_no}: invalid JSON: {exc}") from exc
            if not isinstance(row, dict):
                raise ValueError(f"{path}:{line_no}: expected JSON object")
            rows.append(row)
    return rows


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Build blank per-case human review sheets.")
    parser.add_argument("--dataset", required=True, help="Dataset JSONL path")
    parser.add_argument(
        "--out",
        required=True,
        help="Output sheet path (.csv or .jsonl)",
    )
    parser.add_argument(
        "--hash-source",
        default=None,
        help="Canonical dataset JSONL providing content_hash by case_id",
    )
    group = parser.add_mutually_exclusive_group()
    group.add_argument(
        "--show-candidates",
        dest="show_candidates",
        action="store_true",
        help="Include candidate route/outcome/disposition fields",
    )
    group.add_argument(
        "--hide-candidates",
        dest="show_candidates",
        action="store_false",
        help="Hide candidate fields (default)",
    )
    parser.set_defaults(show_candidates=False)
    return parser


def main(argv: list[str] | None = None) -> int:
    parser = _build_parser()
    args = parser.parse_args(argv)

    dataset_rows = _load_dataset_rows(args.dataset)
    hash_source_rows = (
        _load_dataset_rows(args.hash_source) if args.hash_source is not None else None
    )
    sheet_rows = build_sheet_rows(
        dataset_rows,
        show_candidates=args.show_candidates,
        hash_source_rows=hash_source_rows,
    )
    write_sheet(sheet_rows, args.out)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
