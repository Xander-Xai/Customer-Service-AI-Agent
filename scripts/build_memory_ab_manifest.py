"""Build the Memory/Context A/B manifest (2026-12-03).

Selects up to 24 genuinely context-dependent tasks (the real multi-turn
families) plus long-history and correction cases. Each case is run under three
``SESSION_CONTEXT_STRATEGY`` values (window / full / recent_n) with identical
tools, permissions and business data.

Output rows carry a `history_length` bucket tag derived from the number of
conversation turns so the report can split short/medium/long history.
"""

from __future__ import annotations

import csv
import hashlib
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DATASET = ROOT / "tests/eval/agent_cases_v2.jsonl"
OUT = ROOT / "docs/evaluation/final-20261203/memory-24-v2.csv"
SEED = "csai-final-eval-20261203-memory"

#: Families that require carrying facts across turns.
MEMORY_FAMILIES = (
    "multi_pronoun_reference",
    "multi_clarify_missing_order_id",
    "multi_user_changes_requirement",
    "multi_cancel_mid_turn",
    "hitl_refund_changed_order",
)


def rank(case_id: str) -> str:
    return hashlib.sha256(f"{SEED}:{case_id}".encode()).hexdigest()


def main() -> None:
    rows = [json.loads(line) for line in DATASET.read_text(encoding="utf-8").splitlines() if line]
    pool = [
        row
        for row in rows
        if row["case_id"].rsplit("_", 1)[0] in MEMORY_FAMILIES
        and len(row["conversation_turns"]) > 1
    ]
    by_family: dict[str, list[dict]] = {}
    for row in pool:
        by_family.setdefault(row["case_id"].rsplit("_", 1)[0], []).append(row)
    for members in by_family.values():
        members.sort(key=lambda row: (rank(row["case_id"]), row["case_id"]))

    # Quota per family to reach 24 while covering every family.
    quotas = {
        "multi_pronoun_reference": 7,
        "multi_clarify_missing_order_id": 6,
        "multi_user_changes_requirement": 6,
        "multi_cancel_mid_turn": 4,
        "hitl_refund_changed_order": 1,
    }
    selected: list[dict] = []
    for family, quota in quotas.items():
        selected.extend(by_family.get(family, [])[:quota])
    selected = selected[:24]
    assert len(selected) == 24, len(selected)

    def history_bucket(turns: int) -> str:
        return "short" if turns <= 2 else "medium" if turns <= 4 else "long"

    OUT.parent.mkdir(parents=True, exist_ok=True)
    with OUT.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.writer(handle)
        writer.writerow(
            ["case_id", "group", "family", "history_length", "difficulty", "selection_rule"]
        )
        for row in selected:
            writer.writerow(
                [
                    row["case_id"],
                    "frozen",
                    row["case_id"].rsplit("_", 1)[0],
                    history_bucket(len(row["conversation_turns"])),
                    row["difficulty"],
                    SEED,
                ]
            )
    digest = hashlib.sha256(OUT.read_bytes()).hexdigest()
    print(f"{OUT.name}: {len(selected)} cases sha256={digest}")
    print(json.dumps({row["case_id"].rsplit("_", 1)[0]: 0 for row in selected}, ensure_ascii=False))


if __name__ == "__main__":
    main()
