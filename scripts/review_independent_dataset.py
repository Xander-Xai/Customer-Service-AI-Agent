#!/usr/bin/env python3
"""Owner-authorized review of an independent evaluation dataset.

This turns a *reviewed candidate* dataset into a derived **formal gold** file
without touching any semantic field. Only review state
(``annotation_status`` / ``reviewer`` / ``review_timestamp``) is written, and
those fields are excluded from ``content_hash`` — so every per-case content
hash, and therefore the owner's review of that content, still holds.

It deliberately does **not** upload or invent human decisions. The provenance
of this batch is recorded in the ledger as
``review_method=owner_conversation_batch_attestation`` and
``authorization=<owner-supplied text>`` so a later reader can never confuse it
with a per-case human adjudication elsewhere (e.g. Security-40 automated
adjudication, which is recorded as ``AUTOMATED``).

Safety contract (all enforced, tested):
  * the candidate file's SHA-256 must equal ``--expected-sha256`` (pinned hash
    of the exact bytes the owner reviewed);
  * every case's stored ``content_hash`` must match a fresh recomputation;
  * the optional review pack (``review.csv`` / ``review.jsonl``) must map 1:1
    to the dataset by ``(case_id, content_hash)``;
  * semantic fields are never modified — only review state;
  * ``--dry-run`` reports without writing;
  * the original candidate file is never overwritten (a derived gold path is
    required and must differ from the candidate);
  * re-running with the same pins produces byte-identical output (idempotent).
"""

from __future__ import annotations

import argparse
import csv
import hashlib
import json
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

PROJECT_ROOT = Path(__file__).resolve().parents[1]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

REVIEW_FIELDS = ("annotation_status", "reviewer", "review_timestamp")


def _sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _load_jsonl(path: Path) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    with path.open("r", encoding="utf-8") as handle:
        for line_no, line in enumerate(handle, 1):
            line = line.strip()
            if not line:
                continue
            try:
                rows.append(json.loads(line))
            except json.JSONDecodeError as exc:  # pragma: no cover - validated upstream
                raise SystemExit(f"{path}:{line_no}: invalid JSON: {exc}") from exc
    return rows


def _content_hash(payload: dict[str, Any]) -> str:
    from evaluation.agent_eval.v2_cases import compute_content_hash

    return compute_content_hash(payload)


def _semantic_hash(payload: dict[str, Any]) -> str:
    from evaluation.agent_eval.v2_cases import compute_semantic_hash

    return compute_semantic_hash(payload)


def _read_review_pack(csv_path: Path | None, jsonl_path: Path | None) -> dict[str, dict[str, Any]]:
    """Return ``{case_id: review_row}`` from the review pack, if provided."""

    rows: list[dict[str, Any]] = []
    if jsonl_path is not None:
        rows = _load_jsonl(jsonl_path)
    elif csv_path is not None:
        with csv_path.open("r", encoding="utf-8", newline="") as handle:
            rows = [dict(r) for r in csv.DictReader(handle)]
    mapping: dict[str, dict[str, Any]] = {}
    for row in rows:
        cid = str(row.get("case_id") or "")
        if cid:
            mapping[cid] = row
    return mapping


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--dataset", required=True, type=Path, help="candidate JSONL")
    parser.add_argument("--expected-sha256", required=True, help="pinned candidate file hash")
    parser.add_argument("--reviewer", required=True, help="reviewer name to record")
    parser.add_argument("--decision", default="APPROVED")
    parser.add_argument(
        "--authorization",
        default="OWNER_CONFIRMED_BATCH_VIA_CONVERSATION",
        help="owner authorization label recorded in the ledger",
    )
    parser.add_argument(
        "--review-method",
        default="owner_conversation_batch_attestation",
        help="provenance of this review (kept distinct from AUTOMATED adjudication)",
    )
    parser.add_argument("--timestamp", default=None, help="ISO-8601 UTC; defaults to now")
    parser.add_argument(
        "--annotation-status",
        default="human_confirmed",
        choices=("human_confirmed", "owner_authorized_automated_review"),
        help="status written to every derived row (automated is never human_confirmed)",
    )
    parser.add_argument("--out", required=True, type=Path, help="derived formal gold JSONL")
    parser.add_argument("--ledger", required=True, type=Path, help="per-case review ledger JSONL")
    parser.add_argument("--review-csv", type=Path, default=None)
    parser.add_argument("--review-jsonl", type=Path, default=None)
    parser.add_argument("--dry-run", action="store_true")
    args = parser.parse_args(argv)

    candidate = args.dataset.resolve()
    out_path = args.out.resolve()
    ledger_path = args.ledger.resolve()
    if candidate == out_path:
        raise SystemExit("--out must differ from --dataset (never overwrite the candidate)")
    if candidate == ledger_path or out_path == ledger_path:
        raise SystemExit("--ledger must differ from both --dataset and --out")
    if args.decision.strip().upper() != "APPROVED":
        # Only an explicit owner APPROVAL may promote rows to a formal status.
        raise SystemExit(
            "only --decision APPROVED may promote cases to a formal review status; "
            f"got {args.decision!r}"
        )
    automated = args.annotation_status == "owner_authorized_automated_review"
    if automated and "AUTOMATED" not in args.review_method.upper():
        raise SystemExit(
            "--annotation-status owner_authorized_automated_review requires an "
            "explicit automated --review-method (do not pass it off as human review)"
        )

    raw = candidate.read_bytes()
    actual_sha = _sha256_bytes(raw)
    if actual_sha != args.expected_sha256.strip().lower():
        raise SystemExit(
            f"candidate hash mismatch: got {actual_sha}, expected {args.expected_sha256}. "
            "Refusing to review content the owner did not approve."
        )

    rows = _load_jsonl(candidate)
    if not rows:
        raise SystemExit("candidate dataset is empty")

    timestamp = args.timestamp or datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")

    # 1. content_hash integrity + id uniqueness
    seen: set[str] = set()
    hashes: dict[str, str] = {}
    semantic_hashes: dict[str, str] = {}
    for idx, row in enumerate(rows, 1):
        cid = str(row.get("case_id") or "")
        if not cid:
            raise SystemExit(f"row {idx}: missing case_id")
        if cid in seen:
            raise SystemExit(f"duplicate case_id: {cid}")
        seen.add(cid)
        stored = str(row.get("content_hash") or "")
        recomputed = _content_hash(row)
        if stored != recomputed:
            raise SystemExit(
                f"content_hash mismatch for {cid}: stored {stored}, recomputed {recomputed}"
            )
        stored_semantic = str(row.get("semantic_hash") or "")
        fresh_semantic = _semantic_hash(row)
        if stored_semantic and stored_semantic != fresh_semantic:
            raise SystemExit(
                f"semantic_hash mismatch for {cid}: stored {stored_semantic}, "
                f"recomputed {fresh_semantic}"
            )
        hashes[cid] = stored
        semantic_hashes[cid] = fresh_semantic

    # 2. optional review pack must map 1:1 on (case_id, content_hash)
    pack = _read_review_pack(args.review_csv, args.review_jsonl)
    if (args.review_csv is not None or args.review_jsonl is not None) and not pack:
        raise SystemExit("review pack was provided but contained no rows")
    if pack:
        if set(pack) != seen:
            missing = sorted(seen - set(pack))[:5]
            extra = sorted(set(pack) - seen)[:5]
            raise SystemExit(f"review pack case set differs: missing={missing} extra={extra}")
        for cid, row in pack.items():
            ch = str(row.get("content_hash") or "")
            if ch and ch != hashes[cid]:
                raise SystemExit(f"review pack content_hash mismatch for {cid}")

    gold_sha = "DRY_RUN"
    if not args.dry_run:
        out_path.parent.mkdir(parents=True, exist_ok=True)
        with out_path.open("w", encoding="utf-8") as handle:
            for row in rows:
                reviewed = dict(row)
                reviewed["annotation_status"] = args.annotation_status
                reviewed["reviewer"] = args.reviewer
                reviewed["review_timestamp"] = timestamp
                reviewed["semantic_hash"] = semantic_hashes[str(row["case_id"])]
                handle.write(json.dumps(reviewed, ensure_ascii=False, separators=(",", ":")) + "\n")
        gold_sha = _sha256_bytes(out_path.read_bytes())

        args.ledger.parent.mkdir(parents=True, exist_ok=True)
        with args.ledger.open("w", encoding="utf-8") as handle:
            for row in rows:
                cid = str(row["case_id"])
                pack_row = pack.get(cid, {})
                recommendation = str(pack_row.get("recommended_review_conclusion") or "")
                entry = {
                    "case_id": cid,
                    "content_hash": hashes[cid],
                    "semantic_hash": semantic_hashes[cid],
                    "review_scope_hash": semantic_hashes[cid],
                    "decision": args.decision,
                    "reviewer": args.reviewer,
                    "review_method": args.review_method,
                    "authorization": args.authorization,
                    "dataset_candidate_sha256": actual_sha,
                    "dataset_gold_sha256": gold_sha,
                    "review_timestamp": timestamp,
                    # Keep the generator's own recommendation visible so a later
                    # reader can see the owner approved a row the generator had
                    # flagged for edits. The owner's batch attestation is the
                    # authority; no edits were applied by this script.
                    "generator_recommendation": recommendation or None,
                    "edits_applied": False,
                    "owner_override": recommendation == "approve_with_edits",
                }
                handle.write(json.dumps(entry, ensure_ascii=False, separators=(",", ":")) + "\n")

    summary = {
        "candidate_dataset": str(candidate),
        "candidate_sha256": actual_sha,
        "gold_dataset": str(out_path),
        "gold_sha256": gold_sha,
        "case_count": len(rows),
        "reviewer": args.reviewer,
        "decision": args.decision,
        "review_method": args.review_method,
        "annotation_status": args.annotation_status,
        "authorization": args.authorization,
        "review_timestamp": timestamp,
        "dry_run": args.dry_run,
    }
    print(json.dumps(summary, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
