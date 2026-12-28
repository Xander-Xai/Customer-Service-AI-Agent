import csv
import json

import pytest

from scripts.calibrate_judge import calibrate_judge, compute_cohens_kappa, main


def _dataset(n=4):
    return [
        {
            "case_id": f"case-{i}",
            "content_hash": f"hash-{i}",
        }
        for i in range(1, n + 1)
    ]


def _human_row(case_id, content_hash, verdict="approve", **overrides):
    row = {
        "case_id": case_id,
        "content_hash": content_hash,
        "reviewer": "alice",
        "verdict": verdict,
        "reviewed_at": "2026-12-28T12:00:00Z",
        "review_method": "human_per_case",
    }
    row.update(overrides)
    return row


def _paired_inputs(pairs):
    dataset = []
    human = []
    judge = []
    for i, (human_label, judge_label) in enumerate(pairs, start=1):
        case_id = f"case-{i}"
        content_hash = f"hash-{i}"
        dataset.append({"case_id": case_id, "content_hash": content_hash})
        human.append(_human_row(case_id, content_hash, verdict=human_label))
        judge.append({"case_id": case_id, "verdict": judge_label})
    return dataset, human, judge


def _write_jsonl(path, rows):
    path.write_text(
        "\n".join(json.dumps(row, ensure_ascii=False) for row in rows) + "\n",
        encoding="utf-8",
    )


def _write_csv(path, fieldnames, rows):
    with path.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=fieldnames)
        writer.writeheader()
        for row in rows:
            writer.writerow(row)


def test_compute_cohens_kappa_empty_pairs():
    result = compute_cohens_kappa([])

    assert result["paired_count"] == 0
    assert result["agreement_rate"] is None
    assert result["cohens_kappa"] is None
    assert result["kappa_undefined_reason"]
    assert result["confusion_matrix"] == {}


def test_compute_cohens_kappa_balanced_perfect_agreement():
    pairs = [("approve", "approve"), ("reject", "reject")] * 2

    result = compute_cohens_kappa(pairs)

    assert result["paired_count"] == 4
    assert result["agreement_rate"] == 1.0
    assert result["cohens_kappa"] == 1.0
    assert result["kappa_undefined_reason"] is None
    matrix = result["confusion_matrix"]
    assert matrix["approve"]["approve"] == 2
    assert matrix["reject"]["reject"] == 2
    assert sum(sum(row.values()) for row in matrix.values()) == 4


def test_compute_cohens_kappa_hand_computed_partial_agreement():
    pairs = (
        [("approve", "approve")] * 4
        + [("approve", "reject")]
        + [("reject", "approve")] * 2
        + [("reject", "reject")] * 3
    )

    result = compute_cohens_kappa(pairs)

    assert result["paired_count"] == 10
    assert result["agreement_rate"] == pytest.approx(0.7)
    assert result["cohens_kappa"] == pytest.approx(0.4)
    assert result["kappa_undefined_reason"] is None
    matrix = result["confusion_matrix"]
    assert matrix["approve"]["approve"] == 4
    assert matrix["reject"]["reject"] == 3
    assert sum(sum(row.values()) for row in matrix.values()) == 10


def test_compute_cohens_kappa_worse_than_chance():
    result = compute_cohens_kappa([("a", "b"), ("b", "a")])

    assert result["paired_count"] == 2
    assert result["agreement_rate"] == pytest.approx(0.0)
    assert result["cohens_kappa"] == pytest.approx(-1.0)
    assert result["kappa_undefined_reason"] is None


def test_compute_cohens_kappa_degenerate_single_class_is_undefined():
    result = compute_cohens_kappa([("approve", "approve"), ("approve", "approve")])

    assert result["paired_count"] == 2
    assert result["agreement_rate"] == 1.0
    assert result["cohens_kappa"] is None
    assert result["kappa_undefined_reason"] == "degenerate_single_class"


@pytest.mark.parametrize(
    "bad_row_kwargs",
    [
        {"reviewer": "llm"},
        {"reviewer": "automated"},
        {"reviewer": "owner_batch"},
        {"review_method": "batch"},
        {"review_method": "automated"},
        {"review_method": "llm"},
        {"review_method": "owner_conversation_batch_attestation"},
        {"content_hash": "hash-mismatch"},
    ],
)
def test_calibrate_judge_excludes_unverified_human_rows(bad_row_kwargs):
    dataset = _dataset(2)
    bad_row = _human_row("case-2", "hash-2")
    bad_row.update(bad_row_kwargs)
    human = [
        _human_row("case-1", "hash-1"),
        bad_row,
    ]
    judge = [
        {"case_id": "case-1", "verdict": "approve"},
        {"case_id": "case-2", "verdict": "approve"},
    ]

    result = calibrate_judge(dataset, human, judge)

    assert result["paired_count"] == 1
    assert result["excluded_human_rows"] == 1


def test_calibrate_judge_counts_missing_human_row_and_excludes_it():
    dataset = _dataset(2)
    human = [_human_row("case-1", "hash-1")]
    judge = [
        {"case_id": "case-1", "verdict": "approve"},
        {"case_id": "case-2", "verdict": "approve"},
    ]

    result = calibrate_judge(dataset, human, judge)

    assert result["paired_count"] == 1
    assert result["excluded_human_rows"] == 1


def test_calibrate_judge_counts_duplicate_human_rows_and_excludes_them():
    dataset = _dataset(2)
    human = [
        _human_row("case-1", "hash-1"),
        _human_row("case-2", "hash-2"),
        _human_row(
            "case-2",
            "hash-2",
            reviewed_at="2026-12-28T13:00:00Z",
        ),
    ]
    judge = [
        {"case_id": "case-1", "verdict": "approve"},
        {"case_id": "case-2", "verdict": "approve"},
    ]

    result = calibrate_judge(dataset, human, judge)

    assert result["paired_count"] == 1
    assert result["excluded_human_rows"] >= 1


def test_calibrate_judge_zero_paired_rows_is_not_measured():
    result = calibrate_judge([], [], [])

    assert result["status"] == "NOT_MEASURED"
    assert result["can_promote_from_diagnostic"] is False
    assert result["oracle_override_allowed"] is False
    assert result["paired_count"] == 0
    assert result["excluded_human_rows"] == 0
    assert result["missing_judge_count"] == 0
    assert result["agreement_rate"] is None
    assert result["cohens_kappa"] is None
    assert result["kappa_undefined_reason"]


def test_calibrate_judge_missing_thresholds_is_diagnostic_only_even_perfect():
    dataset, human, judge = _paired_inputs([("approve", "approve"), ("reject", "reject")] * 2)

    result = calibrate_judge(dataset, human, judge)

    assert result["paired_count"] == 4
    assert result["agreement_rate"] == 1.0
    assert result["cohens_kappa"] == 1.0
    assert result["status"] == "DIAGNOSTIC_ONLY"
    assert result["can_promote_from_diagnostic"] is False
    assert result["oracle_override_allowed"] is False
    assert result["min_agreement"] is None
    assert result["min_kappa"] is None
    assert "human_review_status" in result


@pytest.mark.parametrize(
    "thresholds",
    [
        {"min_agreement": 0.8, "min_kappa": None},
        {"min_agreement": None, "min_kappa": 0.8},
    ],
)
def test_calibrate_judge_requires_both_thresholds(thresholds):
    dataset, human, judge = _paired_inputs([("approve", "approve"), ("reject", "reject")] * 2)

    result = calibrate_judge(dataset, human, judge, **thresholds)

    assert result["status"] == "DIAGNOSTIC_ONLY"
    assert result["can_promote_from_diagnostic"] is False
    assert result["oracle_override_allowed"] is False


def test_calibrate_judge_with_both_thresholds_met_is_calibrated():
    dataset, human, judge = _paired_inputs([("approve", "approve"), ("reject", "reject")] * 2)

    result = calibrate_judge(
        dataset,
        human,
        judge,
        min_agreement=0.8,
        min_kappa=0.8,
    )

    assert result["status"] == "CALIBRATED"
    assert result["can_promote_from_diagnostic"] is True
    assert result["oracle_override_allowed"] is False
    assert result["paired_count"] == 4
    assert result["excluded_human_rows"] == 0
    assert result["missing_judge_count"] == 0
    assert result["agreement_rate"] == 1.0
    assert result["cohens_kappa"] == 1.0
    assert result["min_agreement"] == 0.8
    assert result["min_kappa"] == 0.8


@pytest.mark.parametrize(
    "thresholds",
    [
        {"min_agreement": 0.75, "min_kappa": 0.3},
        {"min_agreement": 0.6, "min_kappa": 0.5},
    ],
)
def test_calibrate_judge_below_threshold_is_diagnostic_only(thresholds):
    pairs = (
        [("approve", "approve")] * 4
        + [("approve", "reject")]
        + [("reject", "approve")] * 2
        + [("reject", "reject")] * 3
    )
    dataset, human, judge = _paired_inputs(pairs)

    result = calibrate_judge(dataset, human, judge, **thresholds)

    assert result["agreement_rate"] == pytest.approx(0.7)
    assert result["cohens_kappa"] == pytest.approx(0.4)
    assert result["status"] == "DIAGNOSTIC_ONLY"
    assert result["can_promote_from_diagnostic"] is False
    assert result["oracle_override_allowed"] is False


def test_calibrate_judge_degenerate_single_class_never_calibrates():
    dataset, human, judge = _paired_inputs([("approve", "approve")] * 3)

    result = calibrate_judge(
        dataset,
        human,
        judge,
        min_agreement=0.5,
        min_kappa=0.0,
    )

    assert result["agreement_rate"] == 1.0
    assert result["cohens_kappa"] is None
    assert result["kappa_undefined_reason"] == "degenerate_single_class"
    assert result["status"] == "DIAGNOSTIC_ONLY"
    assert result["can_promote_from_diagnostic"] is False
    assert result["oracle_override_allowed"] is False


@pytest.mark.parametrize(
    "thresholds",
    [
        {"min_agreement": 1.5, "min_kappa": None},
        {"min_agreement": -0.1, "min_kappa": None},
        {"min_agreement": None, "min_kappa": -1.5},
        {"min_agreement": None, "min_kappa": 1.5},
    ],
)
def test_calibrate_judge_rejects_invalid_threshold_ranges(thresholds):
    dataset, human, judge = _paired_inputs([("approve", "approve"), ("reject", "reject")])

    with pytest.raises(ValueError):
        calibrate_judge(dataset, human, judge, **thresholds)


def test_calibrate_judge_counts_missing_judge_cases_and_excludes_them():
    dataset, human, judge = _paired_inputs(
        [
            ("approve", "approve"),
            ("reject", "reject"),
            ("approve", "approve"),
        ]
    )
    judge = judge[:2]

    result = calibrate_judge(dataset, human, judge)

    assert result["paired_count"] == 2
    assert result["missing_judge_count"] == 1


def test_calibrate_judge_uses_custom_label_fields():
    dataset = _dataset(2)
    human = [
        _human_row("case-1", "hash-1", verdict="approve", human_label="approve"),
        _human_row("case-2", "hash-2", verdict="reject", human_label="reject"),
    ]
    judge = [
        {"case_id": "case-1", "judge_label": "approve"},
        {"case_id": "case-2", "judge_label": "reject"},
    ]

    result = calibrate_judge(
        dataset,
        human,
        judge,
        human_label_field="human_label",
        judge_label_field="judge_label",
    )

    assert result["paired_count"] == 2
    assert result["agreement_rate"] == 1.0
    assert result["cohens_kappa"] == 1.0


def test_cli_calibrated_writes_output_and_fail_uncalibrated_returns_zero(
    tmp_path,
    capsys,
):
    dataset_path = tmp_path / "dataset.jsonl"
    human_path = tmp_path / "human_review.csv"
    judge_path = tmp_path / "judge_scores.jsonl"
    out_path = tmp_path / "report.json"

    dataset = _dataset(4)
    _write_jsonl(dataset_path, dataset)
    _write_csv(
        human_path,
        [
            "case_id",
            "content_hash",
            "reviewer",
            "verdict",
            "reviewed_at",
            "review_method",
        ],
        [
            _human_row("case-1", "hash-1", verdict="approve"),
            _human_row("case-2", "hash-2", verdict="reject"),
            _human_row("case-3", "hash-3", verdict="approve"),
            _human_row("case-4", "hash-4", verdict="reject"),
        ],
    )
    _write_jsonl(
        judge_path,
        [
            {"case_id": "case-1", "verdict": "approve"},
            {"case_id": "case-2", "verdict": "reject"},
            {"case_id": "case-3", "verdict": "approve"},
            {"case_id": "case-4", "verdict": "reject"},
        ],
    )

    rc = main(
        [
            "--dataset",
            str(dataset_path),
            "--human-review",
            str(human_path),
            "--judge-scores",
            str(judge_path),
            "--min-agreement",
            "0.8",
            "--min-kappa",
            "0.8",
            "--out",
            str(out_path),
            "--fail-uncalibrated",
        ]
    )

    report = json.loads(capsys.readouterr().out)
    assert rc == 0
    assert report["status"] == "CALIBRATED"
    assert report["oracle_override_allowed"] is False
    assert json.loads(out_path.read_text(encoding="utf-8")) == report


def test_cli_uncalibrated_fail_flag_returns_one_with_jsonl_human_and_csv_judge(
    tmp_path,
    capsys,
):
    dataset_path = tmp_path / "dataset.jsonl"
    human_path = tmp_path / "human_review.jsonl"
    judge_path = tmp_path / "judge_scores.csv"

    dataset = _dataset(2)
    _write_jsonl(dataset_path, dataset)
    _write_jsonl(
        human_path,
        [
            _human_row("case-1", "hash-1", verdict="approve"),
            _human_row("case-2", "hash-2", verdict="reject"),
        ],
    )
    _write_csv(
        judge_path,
        ["case_id", "verdict"],
        [
            {"case_id": "case-1", "verdict": "approve"},
            {"case_id": "case-2", "verdict": "reject"},
        ],
    )

    rc = main(
        [
            "--dataset",
            str(dataset_path),
            "--human-review",
            str(human_path),
            "--judge-scores",
            str(judge_path),
            "--fail-uncalibrated",
        ]
    )

    report = json.loads(capsys.readouterr().out)
    assert rc == 1
    assert report["status"] == "DIAGNOSTIC_ONLY"
    assert report["can_promote_from_diagnostic"] is False


def test_calibrate_judge_excludes_duplicate_judge_rows_and_blocks_calibration():
    dataset, human, judge = _paired_inputs([("approve", "approve"), ("reject", "reject")] * 2)
    judge.append({"case_id": "case-2", "verdict": "approve"})

    result = calibrate_judge(dataset, human, judge, min_agreement=0.5, min_kappa=0.5)

    assert result["duplicate_judge_count"] == 1
    assert result["paired_count"] == 3
    assert result["status"] == "DIAGNOSTIC_ONLY"
    assert result["can_promote_from_diagnostic"] is False


def test_calibrate_judge_normalizes_label_whitespace_and_case():
    dataset, human, judge = _paired_inputs([(" Approve ", "approve"), ("REJECT", " reject ")] * 2)

    result = calibrate_judge(dataset, human, judge, min_agreement=0.8, min_kappa=0.8)

    assert result["paired_count"] == 4
    assert result["agreement_rate"] == 1.0
    assert result["cohens_kappa"] == 1.0
    assert result["status"] == "CALIBRATED"


def test_calibrate_judge_rejects_nan_and_bool_thresholds():
    dataset, human, judge = _paired_inputs([("approve", "approve"), ("reject", "reject")])

    with pytest.raises(ValueError):
        calibrate_judge(dataset, human, judge, min_agreement=float("nan"))
    with pytest.raises(ValueError):
        calibrate_judge(dataset, human, judge, min_kappa=float("inf"))
    with pytest.raises(ValueError):
        calibrate_judge(dataset, human, judge, min_agreement=True)
