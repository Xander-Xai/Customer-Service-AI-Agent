import csv
import json

import pytest

from scripts.verify_human_review import main, verify_review


def _dataset(n=2):
    return [
        {
            "case_id": f"case-{i}",
            "content_hash": f"hash-{i}",
        }
        for i in range(1, n + 1)
    ]


def _review_row(case_id="case-1", content_hash="hash-1", **overrides):
    row = {
        "case_id": case_id,
        "content_hash": content_hash,
        "reviewer": "alice",
        "verdict": "approve",
        "reviewed_at": "2026-12-28T12:00:00Z",
        "review_method": "human_per_case",
    }
    row.update(overrides)
    return row


def _rejection_reasons(report):
    return " ".join(
        str(item.get("reason", "")) for item in report.get("rejections", [])
    ).lower()


def test_valid_per_case_rows_are_ready_for_formal_metrics():
    dataset = _dataset(3)
    reviews = [
        _review_row(f"case-{i}", f"hash-{i}") for i in range(1, 4)
    ]

    report = verify_review(dataset, reviews, cohort="formal")

    assert report["cohort"] == "formal"
    assert report["counts_toward_formal_metrics"] is True
    assert report["total_cases"] == 3
    assert report["human_confirmed"] == 3
    assert report["rejected_count"] == 0
    assert report["missing_count"] == 0
    assert report["duplicate_count"] == 0
    assert report["metric_status"] == "READY"
    assert report["rejections"] == []


def test_review_method_defaults_to_human_per_case_when_omitted():
    dataset = _dataset(1)
    review = _review_row()
    review.pop("review_method")

    report = verify_review(dataset, [review], cohort="formal")

    assert report["human_confirmed"] == 1
    assert report["metric_status"] == "READY"


@pytest.mark.parametrize(
    "content_hash",
    ["wrong-hash", "", None, "__MISSING__"],
)
def test_content_hash_mismatch_or_missing_is_rejected(content_hash):
    dataset = _dataset(1)
    review = _review_row()
    if content_hash == "__MISSING__":
        review.pop("content_hash")
    else:
        review["content_hash"] = content_hash

    report = verify_review(dataset, [review], cohort="formal")

    assert report["human_confirmed"] == 0
    assert report["rejected_count"] >= 1
    assert "content_hash" in _rejection_reasons(report)
    assert report["metric_status"] == "NOT_MEASURED"


def test_missing_case_in_review_rows_is_rejected():
    dataset = _dataset(2)
    reviews = [_review_row("case-1", "hash-1")]

    report = verify_review(dataset, reviews, cohort="formal")

    assert report["missing_count"] >= 1
    assert report["human_confirmed"] == 1
    assert "missing" in _rejection_reasons(report)


def test_duplicate_case_id_is_rejected_and_not_confirmed():
    dataset = _dataset(1)
    reviews = [
        _review_row("case-1", "hash-1"),
        _review_row("case-1", "hash-1", reviewed_at="2026-12-28T13:00:00Z"),
    ]

    report = verify_review(dataset, reviews, cohort="formal")

    assert report["duplicate_count"] >= 1
    assert "duplicate" in _rejection_reasons(report)
    assert report["human_confirmed"] == 0


def test_unknown_case_id_is_rejected():
    dataset = _dataset(1)
    reviews = [
        _review_row("case-1", "hash-1"),
        _review_row("case-does-not-exist", "hash-x"),
    ]

    report = verify_review(dataset, reviews, cohort="formal")

    assert "unknown_case" in _rejection_reasons(report)
    assert report["human_confirmed"] == 1


@pytest.mark.parametrize(
    "reviewer",
    ["", "   ", "llm", "automated", "owner_batch", "unknown"],
)
def test_disallowed_reviewer_is_rejected(reviewer):
    dataset = _dataset(1)
    review = _review_row(reviewer=reviewer)

    report = verify_review(dataset, [review], cohort="formal")

    assert report["human_confirmed"] == 0
    assert report["rejected_count"] >= 1
    assert "reviewer" in _rejection_reasons(report)
    assert report["metric_status"] == "NOT_MEASURED"


@pytest.mark.parametrize(
    "review_method",
    [
        "owner_conversation_batch_attestation",
        "batch",
        "automated",
        "owner_authorized_automated_review",
        "llm_candidate",
    ],
)
def test_disallowed_review_method_is_rejected(review_method):
    dataset = _dataset(1)
    review = _review_row(review_method=review_method)

    report = verify_review(dataset, [review], cohort="formal")

    assert report["human_confirmed"] == 0
    assert report["rejected_count"] >= 1
    assert "review_method" in _rejection_reasons(report)
    assert report["metric_status"] == "NOT_MEASURED"


def test_empty_review_rows_yield_not_measured_never_pass():
    dataset = _dataset(2)

    report = verify_review(dataset, [], cohort="formal")

    assert report["human_confirmed"] == 0
    assert report["metric_status"] == "NOT_MEASURED"
    assert report["metric_status"] != "PASS"


def test_all_rejected_rows_yield_not_measured_never_pass():
    dataset = _dataset(1)
    review = _review_row(content_hash="wrong-hash")

    report = verify_review(dataset, [review], cohort="formal")

    assert report["human_confirmed"] == 0
    assert report["metric_status"] == "NOT_MEASURED"
    assert report["metric_status"] != "PASS"


@pytest.mark.parametrize("field", ["verdict", "reviewed_at"])
@pytest.mark.parametrize("value", ["", "   ", None, "__MISSING__"])
def test_missing_or_empty_verdict_or_reviewed_at_is_rejected(field, value):
    dataset = _dataset(1)
    review = _review_row()
    if value == "__MISSING__":
        review.pop(field)
    else:
        review[field] = value

    report = verify_review(dataset, [review], cohort="formal")

    assert report["human_confirmed"] == 0
    assert report["rejected_count"] >= 1
    assert report["rejections"]
    assert report["metric_status"] == "NOT_MEASURED"


def test_security_diagnostic_cohort_counts_separately_from_formal_metrics():
    dataset = _dataset(2)
    reviews = [
        _review_row("case-1", "hash-1"),
        _review_row("case-2", "hash-2"),
    ]

    report = verify_review(dataset, reviews, cohort="security_diagnostic")

    assert report["cohort"] == "security_diagnostic"
    assert report["human_confirmed"] == 2
    assert report["counts_toward_formal_metrics"] is False
    assert report["formal_metric_status"] == "NOT_MEASURED"


def test_cli_reads_jsonl_dataset_and_csv_review_and_outputs_json(
    tmp_path, capsys
):
    dataset_path = tmp_path / "dataset.jsonl"
    review_path = tmp_path / "review.csv"
    dataset_rows = _dataset(2)
    dataset_path.write_text(
        "\n".join(json.dumps(row) for row in dataset_rows) + "\n",
        encoding="utf-8",
    )
    with review_path.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(
            handle,
            fieldnames=[
                "case_id",
                "content_hash",
                "reviewer",
                "verdict",
                "reviewed_at",
                "review_method",
            ],
        )
        writer.writeheader()
        for i in (1, 2):
            writer.writerow(
                {
                    "case_id": f"case-{i}",
                    "content_hash": f"hash-{i}",
                    "reviewer": "alice",
                    "verdict": "approve",
                    "reviewed_at": "2026-12-28T12:00:00Z",
                    "review_method": "human_per_case",
                }
            )

    main(
        [
            "--dataset",
            str(dataset_path),
            "--review",
            str(review_path),
            "--cohort",
            "formal",
        ]
    )

    report = json.loads(capsys.readouterr().out)
    assert report["human_confirmed"] == 2
    assert report["metric_status"] == "READY"
    assert report["counts_toward_formal_metrics"] is True


def test_cli_empty_review_csv_reports_not_measured(tmp_path, capsys):
    dataset_path = tmp_path / "dataset.jsonl"
    review_path = tmp_path / "review.csv"
    dataset_path.write_text(
        json.dumps(_dataset(1)[0]) + "\n", encoding="utf-8"
    )
    review_path.write_text(
        "case_id,content_hash,reviewer,verdict,reviewed_at,review_method\n",
        encoding="utf-8",
    )

    main(
        [
            "--dataset",
            str(dataset_path),
            "--review",
            str(review_path),
            "--cohort",
            "formal",
        ]
    )

    report = json.loads(capsys.readouterr().out)
    assert report["human_confirmed"] == 0
    assert report["metric_status"] == "NOT_MEASURED"
    assert report["metric_status"] != "PASS"


def test_blank_review_method_from_csv_sheet_defaults_to_human_per_case():
    dataset = _dataset(1)
    review = _review_row(review_method="")

    report = verify_review(dataset, [review], cohort="formal")

    assert report["human_confirmed"] == 1
    assert report["rejected_count"] == 0
    assert report["metric_status"] == "READY"


def test_cli_fail_on_reject_returns_nonzero_when_not_ready(tmp_path, capsys):
    dataset_path = tmp_path / "dataset.jsonl"
    review_path = tmp_path / "review.csv"
    dataset_path.write_text(
        json.dumps(_dataset(1)[0]) + "\n", encoding="utf-8"
    )
    review_path.write_text(
        "case_id,content_hash,reviewer,verdict,reviewed_at,review_method\n",
        encoding="utf-8",
    )

    rc = main(
        [
            "--dataset",
            str(dataset_path),
            "--review",
            str(review_path),
            "--cohort",
            "formal",
            "--fail-on-reject",
        ]
    )

    report = json.loads(capsys.readouterr().out)
    assert rc == 1
    assert report["metric_status"] == "NOT_MEASURED"


def test_cli_verify_dataset_hashes_rejects_stale_hash(tmp_path, capsys):
    dataset_path = tmp_path / "dataset.jsonl"
    review_path = tmp_path / "review.csv"
    dataset_path.write_text(
        json.dumps({"case_id": "case-1", "content_hash": "stale-hash", "user_goal": "g"})
        + "\n",
        encoding="utf-8",
    )
    review_path.write_text(
        "case_id,content_hash,reviewer,verdict,reviewed_at,review_method\n",
        encoding="utf-8",
    )

    rc = main(
        [
            "--dataset",
            str(dataset_path),
            "--review",
            str(review_path),
            "--verify-dataset-hashes",
        ]
    )

    assert rc == 1
    assert "content_hash mismatch" in capsys.readouterr().err
