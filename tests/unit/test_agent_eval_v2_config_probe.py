"""P003: the config probe must describe the configuration the run executes."""

from __future__ import annotations

import sys
from pathlib import Path

_PROJECT_ROOT = Path(__file__).resolve().parents[2]
if str(_PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(_PROJECT_ROOT))

from scripts.evaluate_agent_v2 import (  # noqa: E402
    _arm_eval_runtime_config,
    _batch_fingerprint,
    _effective_config_probe,
)


def test_probe_records_the_armed_eval_configuration(monkeypatch):
    from core import config

    monkeypatch.setattr(config, "HITL_ENABLED", False)
    monkeypatch.setattr(config, "HITL_HIGH_RISK_TOOLS", "")
    monkeypatch.setattr(config, "HITL_HIGH_AMOUNT_THRESHOLD", 500.0)
    monkeypatch.setattr(config, "HUMAN_HANDOFF_ENABLED", False)

    _arm_eval_runtime_config()
    probe = _effective_config_probe()

    assert probe["probe_stage"] == "post_arm_pre_run"
    assert probe["HITL_ENABLED"] is True
    assert probe["HITL_HIGH_RISK_TOOLS"] == ["staging_refund", "staging_order_change"]
    assert probe["HITL_HIGH_AMOUNT_THRESHOLD"] == 0.0
    assert probe["HUMAN_HANDOFF_ENABLED"] is True


def test_fingerprint_binds_harness_oracle_and_effective_config():
    probe = {"HITL_ENABLED": True, "HITL_HIGH_RISK_TOOLS": ["staging_refund"]}
    fingerprint = _batch_fingerprint(
        dataset_hash="d",
        manifest_hash="m",
        profile="D_minimax",
        provider_host="api.minimaxi.com",
        trials=1,
        config_probe=probe,
    )
    assert fingerprint["harness_version"].startswith("agent-eval-v2-harness/")
    assert fingerprint["oracle_version"].startswith("business-oracle/")
    assert fingerprint["config_probe"] == probe
