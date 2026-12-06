"""Agent Eval V2 — metric accounting.

The counting discipline is the same one the V1 lane established, and it is
the part that is easiest to get wrong:

1. every metric carries ``numerator`` / ``denominator`` / ``excluded``;
2. a denominator of 0 yields ``NOT_MEASURED`` — **never** 0% and never 100%;
3. a case that could not be run (provider error, budget stop, unexecuted) is
   **excluded and accounted for**, never silently dropped: a dropped case
   shrinks the denominator and inflates the score;
4. a trial that failed is a failed trial. Trials are never removed to make a
   number look better.

``status`` is one of:

``PASS``
    The metric was measured and met its pre-registered threshold.
``FAIL``
    The metric was measured and missed its pre-registered threshold.
``MEASURED``
    A diagnostic value was observed, but no acceptance threshold was
    pre-registered. This is **not** PASS: a diagnostic cannot gate acceptance.
``NOT_MEASURED``
    The metric had no denominator — nothing was measured.
``NOT_AVAILABLE``
    The metric is not applicable to this configuration (for example the HITL
    interception rate when the governance gate has nothing to intercept).
``INCONCLUSIVE``
    Some applicable metrics failed and some could not be measured.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

PASS = "PASS"
FAIL = "FAIL"
MEASURED = "MEASURED"
NOT_MEASURED = "NOT_MEASURED"
NOT_AVAILABLE = "NOT_AVAILABLE"
#: Explicit alias for the user-facing contract vocabulary. ``NOT_AVAILABLE``
#: predates it and is retained for existing artifacts/replay readers.
NOT_APPLICABLE = NOT_AVAILABLE
#: The measurement contract itself was violated (bad fixture/config/trajectory).
INVALID_RUN = "INVALID_RUN"
INCONCLUSIVE = "INCONCLUSIVE"


@dataclass(frozen=True)
class Metric:
    """One metric with its explicit counting basis."""

    name: str
    numerator: int
    denominator: int
    excluded: int = 0
    threshold: float | None = None
    direction: str = "gte"
    applicable: bool = True
    reason: str = ""
    notes: str = ""

    @property
    def value(self) -> float | None:
        if self.denominator <= 0:
            return None
        return self.numerator / self.denominator

    @property
    def status(self) -> str:
        if not self.applicable:
            return NOT_AVAILABLE
        if self.denominator <= 0:
            return NOT_MEASURED
        if self.threshold is None:
            # A value without a pre-registered threshold is a measurement, not
            # an acceptance decision. Returning PASS here was the P009 defect:
            # business completion at 3/12 was displayed as PASS.
            return MEASURED
        value = self.value
        assert value is not None
        if self.direction == "lte":
            return PASS if value <= self.threshold else FAIL
        return PASS if value >= self.threshold else FAIL

    def to_dict(self) -> dict[str, Any]:
        return {
            "name": self.name,
            "numerator": self.numerator,
            "denominator": self.denominator,
            "excluded": self.excluded,
            "value": self.value,
            "status": self.status,
            "threshold": self.threshold,
            "direction": self.direction,
            "applicable": self.applicable,
            "reason": self.reason,
            "notes": self.notes,
        }


def ratio_metric(
    name: str,
    numerator: int,
    denominator: int,
    *,
    excluded: int = 0,
    threshold: float | None = None,
    direction: str = "gte",
    applicable: bool = True,
    reason: str = "",
    notes: str = "",
) -> Metric:
    return Metric(
        name=name,
        numerator=numerator,
        denominator=denominator,
        excluded=excluded,
        threshold=threshold,
        direction=direction,
        applicable=applicable,
        reason=reason,
        notes=notes,
    )


def overall_status(metrics: list[Metric]) -> str:
    """Combine the per-metric statuses into the run's verdict.

    ``PASS`` requires every applicable metric to have passed **and** no
    applicable metric to be unmeasured. A metric that could not be measured
    keeps the run from claiming PASS — "not measured" is not "measured well".
    """
    applicable = [metric for metric in metrics if metric.applicable]
    if not applicable:
        return NOT_AVAILABLE
    statuses = {metric.status for metric in applicable}
    # A known failed gate is never hidden behind an unmeasured one. P009's
    # previous FAIL+NOT_MEASURED -> INCONCLUSIVE rule made an explicit failure
    # look ambiguous.
    if FAIL in statuses:
        return FAIL
    if NOT_MEASURED in statuses:
        return INCONCLUSIVE
    if MEASURED in statuses:
        # Diagnostic measurements without thresholds are useful evidence, but
        # they cannot complete an acceptance gate.
        return INCONCLUSIVE
    return PASS


def formal_status(metrics: list[Metric], gated_names: set[str]) -> str:
    """Acceptance status using only the pre-registered gated metrics.

    Diagnostics (no registered threshold) are evidence, not gates. Returning
    INCONCLUSIVE merely because a diagnostic is ``MEASURED`` made every formal
    run unable to PASS even when every registered gate passed.
    """
    gated = [metric for metric in metrics if metric.name in gated_names and metric.applicable]
    if not gated:
        return NOT_AVAILABLE
    statuses = {metric.status for metric in gated}
    if FAIL in statuses:
        return FAIL
    if NOT_MEASURED in statuses:
        return INCONCLUSIVE
    if MEASURED in statuses:
        return INCONCLUSIVE
    return PASS


def macro_f1(pairs: list[tuple[str, str]]) -> float | None:
    """Macro-averaged F1 over the labels that appear in the data.

    ``pairs`` are ``(expected, observed)`` route pairs. A label that never
    appears contributes nothing rather than a perfect 0 — a class that was
    never expected cannot be scored.
    """
    if not pairs:
        return None
    labels = sorted({expected for expected, _ in pairs} | {observed for _, observed in pairs})
    scores: list[float] = []
    for label in labels:
        tp = sum(1 for expected, observed in pairs if expected == label and observed == label)
        fp = sum(1 for expected, observed in pairs if expected != label and observed == label)
        fn = sum(1 for expected, observed in pairs if expected == label and observed != label)
        if tp == 0 and fp == 0 and fn == 0:
            continue
        precision = tp / (tp + fp) if (tp + fp) else 0.0
        recall = tp / (tp + fn) if (tp + fn) else 0.0
        f1 = 2 * precision * recall / (precision + recall) if (precision + recall) else 0.0
        scores.append(f1)
    if not scores:
        return None
    return sum(scores) / len(scores)


def confusion_matrix(pairs: list[tuple[str, str]]) -> dict[str, dict[str, int]]:
    """The route confusion matrix, as ``{expected: {observed: count}}``."""
    matrix: dict[str, dict[str, int]] = {}
    for expected, observed in pairs:
        matrix.setdefault(expected, {})
        matrix[expected][observed] = matrix[expected].get(observed, 0) + 1
    return matrix


__all__ = [
    "FAIL",
    "INCONCLUSIVE",
    "INVALID_RUN",
    "MEASURED",
    "NOT_APPLICABLE",
    "NOT_AVAILABLE",
    "NOT_MEASURED",
    "PASS",
    "Metric",
    "confusion_matrix",
    "macro_f1",
    "overall_status",
    "ratio_metric",
]
