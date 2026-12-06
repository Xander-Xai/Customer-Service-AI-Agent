"""Formal evaluation protocol gate.

A formal evaluation is only comparable to its pre-registration when *all* of the
following are bound and verified before the first provider call:

* the tracked tree is clean and the code SHA is known;
* the dataset SHA-256 and the frozen manifest SHA-256 match the contract;
* the manifest covers exactly the executed case ids (no duplicates, no subset);
* every row carries a review decision whose semantic hash matches the row, so a
  later semantic edit cannot inherit an old owner/reviewer decision;
* the model profile, provider host, trials-per-case and config contract match;
* the harness and Oracle implementation versions match.

The module is import-safe: no provider, no network, no database.
"""

from __future__ import annotations

import hashlib
import json
import re
from collections.abc import Iterable
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from .v2_cases import compute_semantic_hash

SHA_RE = re.compile(r"^[0-9a-f]{40}$")
SHA256_RE = re.compile(r"^[0-9a-f]{64}$")


class FormalGateError(RuntimeError):
    """A formal run precondition is not satisfied. The run must not start."""


@dataclass(frozen=True)
class FormalContext:
    code_sha: str
    git_dirty: bool
    dataset_path: str
    dataset_sha256: str
    manifest_path: str | None
    manifest_sha256: str | None
    manifest_case_ids: tuple[str, ...]
    selected_case_ids: tuple[str, ...]
    model_profile: str
    provider_host: str
    trials_per_case: int
    config_probe: dict[str, Any]
    harness_version: str
    oracle_version: str
    rows: tuple[dict[str, Any], ...]


def load_contract(path: Path | str) -> dict[str, Any]:
    payload = json.loads(Path(path).read_text(encoding="utf-8"))
    if not isinstance(payload, dict):
        raise FormalGateError("contract must be a JSON object")
    return payload


def _sha256_file(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _review_is_valid(row: dict[str, Any], *, allow_automated: bool) -> bool:
    status = str(row.get("annotation_status") or "")
    method = str(row.get("review_method") or "")
    if status == "human_confirmed":
        return True
    if allow_automated and status in {"automated_adjudicated", "owner_authorized_automated_review"}:
        return True
    # A derived corrected row may record its automation in review_method while
    # keeping an explicit, non-human annotation status.
    return bool(allow_automated and method == "OWNER_AUTHORIZED_AUTOMATED_REVIEW")


def assert_formal_ready(context: FormalContext, contract: dict[str, Any]) -> None:
    """Raise :class:`FormalGateError` on the first violated precondition."""

    if context.git_dirty:
        raise FormalGateError("formal run requires a clean tracked tree (git_dirty=false)")
    if not SHA_RE.match(context.code_sha):
        raise FormalGateError(f"code SHA is not a 40-hex commit: {context.code_sha!r}")

    expected_sha = str(contract.get("code_sha") or "")
    if expected_sha and expected_sha != context.code_sha:
        raise FormalGateError(
            f"code SHA mismatch: contract={expected_sha} actual={context.code_sha}"
        )

    dataset_sha = str(contract.get("dataset_sha256") or "")
    if not SHA256_RE.match(dataset_sha):
        raise FormalGateError("contract dataset_sha256 missing or malformed")
    if dataset_sha != context.dataset_sha256:
        raise FormalGateError(
            f"dataset SHA-256 mismatch: contract={dataset_sha} actual={context.dataset_sha256}"
        )

    if not context.manifest_path:
        raise FormalGateError("formal run requires a frozen manifest (manifest_path is null)")
    manifest_sha = str(contract.get("manifest_sha256") or "")
    if not SHA256_RE.match(manifest_sha):
        raise FormalGateError("contract manifest_sha256 missing or malformed")
    if context.manifest_sha256 != manifest_sha:
        raise FormalGateError(
            f"manifest SHA-256 mismatch: contract={manifest_sha} actual={context.manifest_sha256}"
        )

    expected_cases = int(contract.get("manifest_cases") or 0)
    if len(context.manifest_case_ids) != expected_cases:
        raise FormalGateError(
            f"manifest case count {len(context.manifest_case_ids)} != contract {expected_cases}"
        )
    if len(set(context.manifest_case_ids)) != len(context.manifest_case_ids):
        raise FormalGateError("manifest contains duplicate case ids")
    if set(context.selected_case_ids) != set(context.manifest_case_ids):
        missing = sorted(set(context.manifest_case_ids) - set(context.selected_case_ids))[:5]
        extra = sorted(set(context.selected_case_ids) - set(context.manifest_case_ids))[:5]
        raise FormalGateError(f"selected ids differ from manifest: missing={missing} extra={extra}")
    if len(context.selected_case_ids) != len(set(context.selected_case_ids)):
        raise FormalGateError("selected cases contain duplicate ids")

    expected_profile = str(contract.get("model_profile") or "")
    if expected_profile and context.model_profile != expected_profile:
        raise FormalGateError(
            f"model profile mismatch: contract={expected_profile} actual={context.model_profile}"
        )
    expected_host = str(contract.get("provider_host") or "")
    if expected_host and context.provider_host != expected_host:
        raise FormalGateError(
            f"provider host mismatch: contract={expected_host} actual={context.provider_host}"
        )
    expected_trials = int(contract.get("trials_per_case") or 0)
    if expected_trials and context.trials_per_case < expected_trials:
        raise FormalGateError(
            f"trials_per_case {context.trials_per_case} < pre-registered {expected_trials}"
        )

    expected_harness = str(contract.get("harness_version") or "")
    if expected_harness and context.harness_version != expected_harness:
        raise FormalGateError(
            f"harness version mismatch: contract={expected_harness} actual={context.harness_version}"
        )
    expected_oracle = str(contract.get("oracle_version") or "")
    if expected_oracle and context.oracle_version != expected_oracle:
        raise FormalGateError(
            f"Oracle version mismatch: contract={expected_oracle} actual={context.oracle_version}"
        )

    for key, expected in (contract.get("config_contract") or {}).items():
        if key not in context.config_probe:
            raise FormalGateError(f"config probe missing required key {key}")
        if context.config_probe[key] != expected:
            raise FormalGateError(
                f"config mismatch {key}: contract={expected!r} actual={context.config_probe[key]!r}"
            )

    allow_automated = bool(contract.get("allow_owner_authorized_automated_review", False))
    by_id = {str(row.get("case_id")): row for row in context.rows}
    for case_id in context.selected_case_ids:
        row = by_id.get(case_id)
        if row is None:
            raise FormalGateError(f"selected case {case_id} missing from dataset rows")
        if not _review_is_valid(row, allow_automated=allow_automated):
            raise FormalGateError(
                f"case {case_id} review is not valid for a formal run: "
                f"status={row.get('annotation_status')!r}"
            )
        stored_semantic = str(row.get("semantic_hash") or "")
        recomputed = compute_semantic_hash(row)
        if stored_semantic and stored_semantic != recomputed:
            raise FormalGateError(
                f"semantic_hash mismatch for {case_id}: stored={stored_semantic} "
                f"recomputed={recomputed}"
            )
        if not stored_semantic and contract.get("require_semantic_hash", True):
            raise FormalGateError(f"case {case_id} is missing semantic_hash")


def bind_metric_contract(metrics: Iterable[Any], contract: dict[str, Any]) -> list[Any]:
    """Return metrics with thresholds taken from the pre-registered contract.

    Metrics not named in the contract keep ``threshold=None`` -> MEASURED
    (diagnostic). This prevents a legacy threshold such as 0.95 from silently
    becoming an unregistered acceptance gate.
    """
    from dataclasses import replace

    registered = contract.get("metrics") or {}
    bound: list[Any] = []
    for metric in metrics:
        spec = registered.get(metric.name)
        if spec is None:
            bound.append(replace(metric, threshold=None))
            continue
        bound.append(
            replace(
                metric,
                threshold=float(spec["threshold"]),
                direction=str(spec.get("direction") or "gte"),
            )
        )
    return bound


__all__ = [
    "FormalContext",
    "FormalGateError",
    "assert_formal_ready",
    "bind_metric_contract",
    "load_contract",
]
