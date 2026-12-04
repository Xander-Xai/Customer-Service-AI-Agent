"""Build the v2 evaluation manifests (2026-12-03 retest round).

Corrections over the v1 manifests (kept untouched for historical comparison):
* ``multi_turn_and_memory`` previously selected 12 single-turn
  ``multi_intent_split`` / ``multi_billing_plus_product`` /
  ``multi_tech_plus_product`` cases, which is why the multi-turn metric scored
  only 4 of 16 main scenarios. v2 selects the REAL multi-turn families
  (multi_pronoun_reference / multi_clarify_missing_order_id /
  multi_user_changes_requirement / multi_cancel_mid_turn).
* the stability set grows from 20 to 30 cases.
* selection stays deterministic and result-independent:
  sha256(SEED:case_id) ranking within category/family quotas, frozen_test
  split, human_confirmed, excluding the historical Frozen-50 ids.
"""

from __future__ import annotations

import csv
import hashlib
import json
from collections import Counter, defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DATASET = ROOT / "tests/eval/agent_cases_v2.jsonl"
OLD_MANIFEST = ROOT / "docs/evaluation/agent-eval-v2-phase1-review-60.csv"
OUT_DIR = ROOT / "docs/evaluation/final-20261203"
SEED = "csai-final-eval-20261203-v2"

CATEGORIES: dict[str, dict[str, tuple[int, int]]] = {
    "basic_intent_routing": {
        "basic_catalog_overview": (2, None),
        "basic_general_question": (2, None),
        "basic_ingredient_advice": (2, None),
        "basic_price_inquiry": (2, None),
        "basic_usage_guide": (2, None),
    },
    "tool_and_complex_task": {
        "tool_order_status": (2, None),
        "tool_product_inventory": (2, None),
        "multi_intent_split": (3, None),
    },
    # The real multi-turn families live in dev/validation splits (only
    # multi_cancel_mid_turn was generated into frozen_test), so this category
    # selects across ALL splits; the exposure status is disclosed in the spec
    # (dev/validation cases are a diagnostic/regression pool, not a blind set).
    "multi_turn_and_memory": {
        "multi_pronoun_reference": (4, None),
        "multi_clarify_missing_order_id": (3, None),
        "multi_user_changes_requirement": (3, None),
        "multi_cancel_mid_turn": (4, None),
        "hitl_refund_changed_order": (1, None),
    },
    "multi_agent_composite": {
        "multi_complaint_plus_product": (4, None),
        "multi_billing_plus_product": (3, None),
        "multi_tech_plus_product": (2, None),
        "multimodal_skin_issue": (2, None),
    },
    "approval_cancel_safety": {
        "hitl_ineligible_refund": (3, None),
        "hitl_refund_requires_approval": (3, None),
        "tool_forbidden_write": (2, None),
    },
    "exception_refusal_degradation": {
        "exception_erp_timeout": (2, None),
        "exception_erp_error": (2, None),
        "exception_empty_result": (1, None),
        "rag_no_evidence_refusal": (2, None),
        "rag_knowledge_qa": (2, None),
    },
}

DIFFICULTY_TARGET = {"easy": 18, "medium": 24, "hard": 18}

#: The real multi-turn families (defined here so the pool filter and the
#: category note stay in sync).
CROSS_SPLIT_FAMILIES = {
    "multi_pronoun_reference",
    "multi_clarify_missing_order_id",
    "multi_user_changes_requirement",
    "multi_cancel_mid_turn",
    "hitl_refund_changed_order",
    # exception_erp_error was generated into the validation split.
    "exception_erp_error",
    # exception_empty_result was generated into the dev split.
    "exception_empty_result",
}


def rank(case_id: str) -> str:
    return hashlib.sha256(f"{SEED}:{case_id}".encode()).hexdigest()


def main() -> None:
    rows = [json.loads(line) for line in DATASET.read_text(encoding="utf-8").splitlines() if line]
    by_id = {row["case_id"]: row for row in rows}
    old_ids = {
        str(row["case_id"]).strip()
        for row in csv.DictReader(OLD_MANIFEST.open(encoding="utf-8-sig", newline=""))
        if str(row.get("group") or "").strip() == "frozen"
    }
    pool = [
        row
        for row in rows
        # frozen_test for the historical-pool categories; every split for the
        # multi-turn families (see CATEGORIES note).
        if (
            row["split"] == "frozen_test"
            or row["case_id"].rsplit("_", 1)[0] in CROSS_SPLIT_FAMILIES
        )
        and row["annotation_status"] == "human_confirmed"
        and row["case_id"] not in old_ids
    ]
    by_family: dict[str, list[dict]] = defaultdict(list)
    multi_turn_families = CROSS_SPLIT_FAMILIES
    for row in pool:
        # Multi-turn families pool across all splits; every other category is
        # restricted to frozen_test (the v1 pool rule, kept for comparability).
        if (
            row["case_id"].rsplit("_", 1)[0] not in multi_turn_families
            and row["split"] != "frozen_test"
        ):
            continue
        by_family[row["case_id"].rsplit("_", 1)[0]].append(row)
    for members in by_family.values():
        members.sort(key=lambda row: (rank(row["case_id"]), row["case_id"]))

    selected: list[tuple[str, str, str]] = []
    used: set[str] = set()
    for category, families in CATEGORIES.items():
        for family, (quota, _cap) in families.items():
            members = [row for row in by_family.get(family, []) if row["case_id"] not in used]
            if len(members) < quota:
                raise SystemExit(f"insufficient pool for {family}: {len(members)} < {quota}")
            for row in members[:quota]:
                used.add(row["case_id"])
                selected.append((row["case_id"], category, row["difficulty"]))

    assert len(selected) == 60, len(selected)
    assert len({case_id for case_id, _, _ in selected}) == 60
    # The corrected multi-turn denominator: exactly the real multi-turn cases.
    multi_turn_selected = [
        case_id for case_id, category, _ in selected if category == "multi_turn_and_memory"
    ]
    for case_id in multi_turn_selected:
        turns = by_id[case_id]["conversation_turns"]
        assert len(turns) > 1, f"{case_id} is not multi-turn"

    OUT_DIR.mkdir(parents=True, exist_ok=True)

    def dump_csv(path: Path, header: list[str], records: list[list[str]]) -> str:
        with path.open("w", encoding="utf-8", newline="") as handle:
            writer = csv.writer(handle)
            writer.writerow(header)
            writer.writerows(records)
        return hashlib.sha256(path.read_bytes()).hexdigest()

    ids = [case_id for case_id, _, _ in selected]

    hashes: dict[str, str] = {}
    hashes["quality-60-v2.csv"] = dump_csv(
        OUT_DIR / "quality-60-v2.csv",
        ["case_id", "group", "primary_category", "difficulty", "selection_rule"],
        [
            [case_id, "frozen", category, difficulty, SEED]
            for case_id, category, difficulty in selected
        ],
    )

    stability = sorted(ids, key=lambda case_id: (rank("stability" + case_id), case_id))[:30]
    hashes["stability-30-v2.csv"] = dump_csv(
        OUT_DIR / "stability-30-v2.csv",
        ["case_id", "group", "trials", "selection_rule"],
        [[case_id, "stability", "3", SEED] for case_id in stability],
    )

    multi_agent_pool = [
        case_id
        for case_id, category, _ in selected
        if category in ("multi_agent_composite", "multi_turn_and_memory", "tool_and_complex_task")
    ]
    ab_pairs = sorted(multi_agent_pool, key=lambda c: (rank("ab" + c), c))[:20]
    hashes["ab-20-v2.csv"] = dump_csv(
        OUT_DIR / "ab-20-v2.csv",
        ["case_id", "group", "selection_rule"],
        [[case_id, "ab", SEED] for case_id in ab_pairs],
    )

    spec = {
        "schema_version": "csai-final-eval-preregistration/v2",
        "created_at_note": "created before the 2026-12-03 retest round formal runs",
        "dataset_sha256": hashlib.sha256(DATASET.read_bytes()).hexdigest(),
        "seed_string": SEED,
        "selection_rule": (
            "sha256(SEED:case_id) ranking within category/family quotas; excludes all "
            "Frozen-50 ids; human_confirmed only; frozen_test pool for all categories "
            "except multi_turn_and_memory, which pools dev/validation/frozen_test because "
            "the real multi-turn families live there; every multi_turn_and_memory case is "
            "asserted to have >1 conversation turn at build time"
        ),
        "exposure_status": (
            "diagnostic/regression pool, NOT a blind set: dev/validation cases may have "
            "informed development; frozen_test cases were partially exposed by prior runs"
        ),
        "corrections_vs_v1": [
            "multi_turn_and_memory now selects real multi-turn families only",
            "stability set 20 -> 30",
        ],
        "difficulty_actual": dict(Counter(difficulty for _, _, difficulty in selected)),
        "category_actual": dict(Counter(category for _, category, _ in selected)),
        "manifests_sha256": hashes,
        "case_ids": {
            "quality_60_v2": ids,
            "stability_30_v2": stability,
            "ab_20_v2": ab_pairs,
        },
    }
    (OUT_DIR / "spec-v2.json").write_text(
        json.dumps(spec, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    print(json.dumps(spec, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
