"""Regression tests for the 2026-12-03 statistics/tooling fixes.

Covers:
* ``scripts/replay_eval_statistics.py`` recomputation and consistency checks
  (the stability report narrative contradicted its own raw data);
* the harness ``--expect-config`` fail-fast contract;
* manifest id parsing for both the formal frozen manifest and derived
  experiment manifests, including cross-split manifests.
"""

from __future__ import annotations

import importlib.util
import json
import sys
from pathlib import Path

import pytest

_PROJECT_ROOT = Path(__file__).resolve().parents[2]
if str(_PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(_PROJECT_ROOT))


def _load_module(name: str, path: Path):
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    assert spec and spec.loader
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


REPLAY = _load_module(
    "replay_eval_statistics", _PROJECT_ROOT / "scripts" / "replay_eval_statistics.py"
)


def _report(tmp_path: Path, per_case: dict[str, list[bool]], *, metrics=None) -> Path:
    results = []
    for case_id, outcomes in per_case.items():
        for trial, passed in enumerate(outcomes, start=1):
            results.append(
                {
                    "case_id": case_id,
                    "trial": trial,
                    "verdict": {"passed": passed},
                }
            )
    payload = {"results": results, "metrics": metrics or []}
    path = tmp_path / "report.json"
    path.write_text(json.dumps(payload), encoding="utf-8")
    return path


def test_replay_recomputes_consistent_distribution(tmp_path):
    path = _report(
        tmp_path,
        {"a": [True, True, True], "b": [True, True, False], "c": [False, False, False]},
    )
    result = REPLAY.replay(path)
    assert result["all_consistent"], result["checks"]
    assert result["pass_count_distribution"] == {"0": 1, "1": 0, "2": 1, "3": 1}
    assert result["pass_power_k"] == 1
    assert result["pass_at_k"] == 2
    assert result["trial_pass_total"] == 5


def test_replay_flags_reported_metric_mismatch(tmp_path):
    path = _report(
        tmp_path,
        {"a": [True, True, True]},
        metrics=[
            {
                "check": "pass_power_k",
                "numerator": 0,
                "denominator": 1,
                "value": 0.0,
            }
        ],
    )
    result = REPLAY.replay(path)
    assert not result["all_consistent"]
    assert any(
        check["check"] == "reported_pass_power_k_numerator" and not check["passed"]
        for check in result["checks"]
    )


def test_replay_cli_exit_code(tmp_path, monkeypatch):
    good_dir = tmp_path / "good"
    good_dir.mkdir()
    good = _report(good_dir, {"a": [True, False, True]})
    monkeypatch.setattr(sys, "argv", ["replay_eval_statistics.py", str(good)])
    assert REPLAY.main() == 0


# --- harness config contract ------------------------------------------------


def _load_harness():
    return _load_module(
        "evaluate_agent_v2_under_test", _PROJECT_ROOT / "scripts" / "evaluate_agent_v2.py"
    )


def test_expect_config_parsing_and_contract():
    harness = _load_harness()
    expected = harness._parse_expect_config(
        ["ROUTING_COMPLEXITY_THRESHOLD=100000", "MODE_UPGRADE_ENABLED=false"]
    )
    assert expected == {
        "ROUTING_COMPLEXITY_THRESHOLD": "100000",
        "MODE_UPGRADE_ENABLED": "false",
    }
    good_probe = {"ROUTING_COMPLEXITY_THRESHOLD": 100000, "MODE_UPGRADE_ENABLED": False}
    harness._assert_config_contract(good_probe, expected)  # must not raise
    bad_probe = {"ROUTING_COMPLEXITY_THRESHOLD": 50, "MODE_UPGRADE_ENABLED": False}
    with pytest.raises(SystemExit):
        harness._assert_config_contract(bad_probe, expected)


def test_expect_config_rejects_unknown_key():
    harness = _load_harness()
    with pytest.raises(SystemExit):
        harness._assert_config_contract({"KNOWN": 1}, {"UNKNOWN_KEY": "1"})


# --- manifest parsing -------------------------------------------------------


def test_manifest_keeps_frozen_group_filtering_for_review_manifest(tmp_path):
    harness = _load_harness()
    manifest = tmp_path / "review.csv"
    manifest.write_text("case_id,group\nc1,frozen\nc2,dev\nc3,frozen\n", encoding="utf-8")
    assert harness._manifest_ids(manifest) == ["c1", "c3"]


def test_manifest_accepts_derived_experiment_groups(tmp_path):
    harness = _load_harness()
    for group in ("stability", "ab", "fastpath"):
        manifest = tmp_path / f"{group}.csv"
        manifest.write_text(f"case_id,group\nc1,{group}\nc2,{group}\n", encoding="utf-8")
        assert harness._manifest_ids(manifest) == ["c1", "c2"]


def test_manifest_rejects_duplicates_and_empty(tmp_path):
    harness = _load_harness()
    duplicate = tmp_path / "dup.csv"
    duplicate.write_text("case_id,group\nc1,frozen\nc1,frozen\n", encoding="utf-8")
    with pytest.raises(SystemExit):
        harness._manifest_ids(duplicate)
    empty = tmp_path / "empty.csv"
    empty.write_text("case_id,group\n", encoding="utf-8")
    with pytest.raises(SystemExit):
        harness._manifest_ids(empty)
