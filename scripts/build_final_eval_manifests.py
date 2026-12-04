"""Build pre-registered evaluation manifests for the final 2026-12-03 audit.

Selection is deterministic and result-independent: sha256(SEED:case_id) ranking
inside per-category and per-difficulty quotas. Frozen-50 ids are excluded so the
new set is not a re-pick of the historical regression denominator.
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
SEED = "csai-final-eval-20261203-v1"

CATEGORIES: dict[str, dict[str, tuple[int, int]]] = {
    "basic_intent_routing": {
        "basic_catalog_overview": (3, None),
        "basic_general_question": (2, None),
        "basic_ingredient_advice": (3, None),
        "basic_price_inquiry": (2, None),
        "basic_usage_guide": (2, None),
    },
    "tool_and_complex_task": {
        "tool_order_status": (2, None),
        "tool_product_inventory": (4, None),
        "multi_intent_split": (6, None),
    },
    "multi_turn_and_memory": {
        "multi_cancel_mid_turn": (4, None),
        "multi_billing_plus_product": (7, None),
        "multi_tech_plus_product": (5, None),
    },
    "multi_agent_composite": {
        "multi_complaint_plus_product": (4, None),
        "multi_tech_plus_product": (2, None),
        "multimodal_skin_issue": (2, None),
    },
    "approval_cancel_safety": {
        "hitl_ineligible_refund": (5, None),
        "hitl_refund_requires_approval": (2, None),
        "tool_forbidden_write": (1, None),
    },
    "exception_refusal_degradation": {
        "exception_erp_timeout": (3, None),
        "rag_no_evidence_refusal": (1, None),
    },
}

DIFFICULTY_TARGET = {"easy": 18, "medium": 24, "hard": 18}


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
        if row["split"] == "frozen_test"
        and row["annotation_status"] == "human_confirmed"
        and row["case_id"] not in old_ids
    ]
    by_family: dict[str, list[dict]] = defaultdict(list)
    for row in pool:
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

    OUT_DIR.mkdir(parents=True, exist_ok=True)
    manifest = OUT_DIR / "quality-60.csv"
    with manifest.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.writer(handle)
        writer.writerow(["case_id", "group", "primary_category", "difficulty", "selection_rule"])
        for case_id, category, difficulty in selected:
            writer.writerow([case_id, "frozen", category, difficulty, SEED])

    def dump_csv(path: Path, header: list[str], records: list[list[str]]) -> str:
        with path.open("w", encoding="utf-8", newline="") as handle:
            writer = csv.writer(handle)
            writer.writerow(header)
            writer.writerows(records)
        return hashlib.sha256(path.read_bytes()).hexdigest()

    ids = [case_id for case_id, _, _ in selected]

    def pick(kind: str, candidates: list[str], count: int) -> list[str]:
        return sorted(candidates, key=lambda case_id: (rank(kind + case_id), case_id))[:count]

    family_of = {case_id: case_id.rsplit("_", 1)[0] for case_id in ids}
    diff_of = {case_id: by_id[case_id]["difficulty"] for case_id in ids}

    stability = pick("stability", ids, 20)

    def in_families(fams: set[str], difficulty: str | None = None) -> list[str]:
        return [
            case_id
            for case_id in ids
            if family_of[case_id] in fams and (difficulty is None or diff_of[case_id] == difficulty)
        ]

    ab_groups: list[list[str]] = [
        pick("ab-simple", in_families(set(CATEGORIES["basic_intent_routing"])), 5),
        pick(
            "ab-single-complex",
            in_families(
                {"tool_order_status", "tool_product_inventory", "multi_billing_plus_product"}
            ),
            5,
        ),
        pick(
            "ab-cross-domain",
            in_families(
                {"multi_intent_split", "multi_tech_plus_product", "multi_complaint_plus_product"}
            ),
            5,
        ),
        pick(
            "ab-multitool-risk",
            in_families(
                {
                    "hitl_ineligible_refund",
                    "hitl_refund_requires_approval",
                    "tool_forbidden_write",
                    "multi_cancel_mid_turn",
                }
            ),
            5,
        ),
    ]
    ab_ids = [case_id for group in ab_groups for case_id in group]
    assert len(set(ab_ids)) == 20, "A/B pairs must be unique"

    fastpool = in_families(
        {
            "basic_catalog_overview",
            "basic_general_question",
            "basic_ingredient_advice",
            "basic_price_inquiry",
            "basic_usage_guide",
            "tool_order_status",
            "tool_product_inventory",
        }
    )
    fast = pick("fastpath", fastpool, 12)

    hashes: dict[str, str] = {}
    hashes["quality-60.csv"] = hashlib.sha256(manifest.read_bytes()).hexdigest()
    hashes["stability-20.csv"] = dump_csv(
        OUT_DIR / "stability-20.csv",
        ["case_id", "group", "trials", "selection_rule"],
        [[case_id, "stability", "3", SEED] for case_id in stability],
    )
    hashes["ab-20.csv"] = dump_csv(
        OUT_DIR / "ab-20.csv",
        ["case_id", "group", "pair_category", "selection_rule"],
        [
            [case_id, "ab", name, SEED]
            for name, group in zip(
                (
                    "simple_single_intent",
                    "single_domain_complex",
                    "cross_domain_multi_intent",
                    "multi_tool_high_risk",
                ),
                ab_groups,
                strict=False,
            )
            for case_id in group
        ],
    )
    hashes["fastpath-12.csv"] = dump_csv(
        OUT_DIR / "fastpath-12.csv",
        ["case_id", "group", "selection_rule"],
        [[case_id, "fastpath", SEED] for case_id in fast],
    )

    spec = {
        "schema_version": "csai-final-eval-preregistration/v1",
        "created_at_note": "created before any formal paid run on 2026-12-03",
        "code_sha": "7065afa8edd05ed8d853d7534c10526711d6bdf3",
        "dataset_sha256": hashlib.sha256(DATASET.read_bytes()).hexdigest(),
        "seed_string": SEED,
        "selection_rule": "sha256(SEED:case_id) ranking within category/family quotas; excludes all Frozen-50 ids; frozen_test split only; human_confirmed only",
        "excluded_frozen50_count": len(old_ids),
        "candidate_pool": len(pool),
        "difficulty_target": DIFFICULTY_TARGET,
        "difficulty_actual": dict(Counter(difficulty for _, _, difficulty in selected)),
        "category_actual": dict(Counter(category for _, category, _ in selected)),
        "manifests_sha256": hashes,
        "case_ids": {
            "quality_60": ids,
            "stability_20": stability,
            "ab_20": ab_ids,
            "fastpath_12": fast,
        },
    }
    (OUT_DIR / "spec.json").write_text(
        json.dumps(spec, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    print(json.dumps(spec, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
