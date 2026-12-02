#!/usr/bin/env python3
"""Revert auto-scored RAG labels to model candidates and build Xander's batch.

Why this exists
---------------
A previous pass wrote ``reviewed_gold.jsonl`` from a hard-coded grade table and
set ``annotation_method=human`` / ``annotator=Xander``. No such human judgment
exists in the repository, PRs or issues: those fields were fabricated, so the
file was removed. This tool restores the honest state:

* the original 26-row candidate pack stays untouched as the audit trail;
* the automatic grades are retained **as suggestions only**, in
  ``review_context.model_suggestion``, on ``DRAFT_UNVERIFIED`` +
  ``llm_suggested`` rows — never as a ``relevance_grade`` or a human label;
* candidate documents whose content is only a question (no answer body) are
  flagged ``QUESTION_ONLY_FAQ_NO_ANSWER_BODY``: a question cannot be answer
  evidence, whatever lexical score it receives;
* one batch sheet is produced so Xander can confirm/override the ambiguous
  rows in a single pass instead of re-labelling from scratch.

No retrieval score, provider call or network access is involved.

Usage::

    python3 scripts/prepare_rag_xander_batch.py
    python3 scripts/prepare_rag_xander_batch.py --summary
"""

from __future__ import annotations

import argparse
import json
import sys
from collections import Counter
from pathlib import Path
from typing import Any

REPO_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO_ROOT / "scripts"))

from gold_label_contract import (  # noqa: E402
    LABEL_STATUS_DRAFT,
    METHOD_LLM_SUGGESTED,
    SCHEMA_VERSION,
    corpus_sha256,
    validate_records,
)

DEFAULT_CANDIDATES = (
    REPO_ROOT / "tests" / "eval" / "gold_labels" / "candidate_review_20261202.jsonl"
)
DEFAULT_CORPUS = REPO_ROOT / "data" / "knowledge_base" / "knowledge_base_5000.jsonl"
DEFAULT_OUT = REPO_ROOT / "tests" / "eval" / "gold_labels" / "auto_scored_candidates_20261202.jsonl"
DEFAULT_BATCH = REPO_ROOT / "tests" / "eval" / "gold_labels" / "xander_batch_confirm_20261202.md"
ANNOTATOR = "coding-agent-candidate-v1"

QUESTION_ONLY = "QUESTION_ONLY_FAQ_NO_ANSWER_BODY"
WEAK_OR_CLOSE = "WEAK_OR_TOPICALLY_CLOSE"
NO_ANSWER_CONFIRM = "NO_ANSWER_EXCLUSION_TO_CONFIRM"

# The agent's earlier automatic scoring, kept for audit only. These are NOT
# human judgments and are never emitted as relevance_grade.
MODEL_SUGGESTIONS: dict[str, tuple[str, int | None, str]] = {
    "cand_policy_01": ("JUDGED", 2, "exact FAQ topic: coupon portion refund"),
    "cand_policy_02": ("JUDGED", 2, "exact FAQ topic: partial refund steps"),
    "cand_policy_03": ("JUDGED", 2, "exact FAQ topic: allergy return + proof"),
    "cand_policy_04": ("JUDGED", 2, "exact FAQ topic: locker/station delivery"),
    "cand_policy_05": ("JUDGED", 2, "regulation summary covers efficacy claims and filing"),
    "cand_policy_06": ("JUDGED", 1, "regulation summary mentions labelling only indirectly"),
    "cand_product_07": ("JUDGED", 2, "exact product-comparison FAQ topic"),
    "cand_product_08": ("JUDGED", 2, "exact recommendation FAQ topic"),
    "cand_product_09": ("JUDGED", 2, "exact moisturising-set FAQ topic"),
    "cand_product_10": ("JUDGED", 2, "exact first-order discount FAQ topic"),
    "cand_product_11": ("JUDGED", 2, "exact sensitive-season FAQ topic"),
    "cand_rewrite_12": ("JUDGED", 2, "colloquial rewrite of exact mask FAQ"),
    "cand_rewrite_13": ("JUDGED", 2, "colloquial rewrite of exact heat FAQ"),
    "cand_rewrite_14": ("JUDGED", 2, "colloquial rewrite of exact allergy FAQ"),
    "cand_rewrite_15": ("JUDGED", 2, "colloquial rewrite of exact ingredient FAQ"),
    "cand_rewrite_16": ("JUDGED", 2, "colloquial rewrite of exact ingredient FAQ"),
    "cand_near_distractor_17": ("JUDGED", 0, "near句式 distractor: different ingredients"),
    "cand_near_distractor_18": ("JUDGED", 0, "near句式 distractor: different product"),
    "cand_near_distractor_19": ("JUDGED", 0, "near句式 distractor: different intent"),
    "cand_near_distractor_20": ("JUDGED", 0, "same ingredient but no alternative guidance"),
    "cand_near_distractor_21": ("JUDGED", 0, "operation steps do not answer arrival time"),
    "cand_no_answer_22": ("EXCLUDED", None, "no order-level arrival fact in corpus"),
    "cand_no_answer_23": ("EXCLUDED", None, "no account risk-control fact in corpus"),
    "cand_no_answer_24": ("EXCLUDED", None, "no ticket-level status fact in corpus"),
    "cand_no_answer_25": ("EXCLUDED", None, "no warehouse cut-off fact in corpus"),
    "cand_no_answer_26": ("EXCLUDED", None, "no approval-person fact in corpus"),
}


def _load(path: Path) -> list[dict[str, Any]]:
    return [
        json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()
    ]


def is_question_only(doc: dict[str, Any]) -> bool:
    """Whether a corpus document contains only a question, with no answer body."""
    content = str(doc.get("content") or "").strip()
    title = str(doc.get("title") or "").strip()
    if not content:
        return True
    if content == title:
        return True
    return content.endswith("？") and "。" not in content and len(content) < 120


def build(
    candidates: list[dict[str, Any]], corpus: list[dict[str, Any]]
) -> tuple[list[dict[str, Any]], list[dict[str, Any]], list[str]]:
    docs = {str(doc.get("id") or ""): doc for doc in corpus}
    rows: list[dict[str, Any]] = []
    batch: list[dict[str, Any]] = []
    errors: list[str] = []
    for record in candidates:
        query_id = str(record.get("query_id") or "")
        suggestion = MODEL_SUGGESTIONS.get(query_id)
        if suggestion is None:
            errors.append(f"{query_id}: no automatic suggestion on record")
            continue
        suggested_status, suggested_grade, rationale = suggestion
        doc = docs.get(str(record.get("doc_id") or ""), {})
        q_only = is_question_only(doc)
        scenario = str((record.get("review_context") or {}).get("scenario") or "")
        if q_only:
            reason = QUESTION_ONLY
        elif scenario == "no_answer" or suggested_status == "EXCLUDED":
            reason = NO_ANSWER_CONFIRM
        else:
            reason = WEAK_OR_CLOSE

        row = dict(record)
        context = dict(record.get("review_context") or {})
        context["model_suggestion"] = {
            "status": suggested_status,
            "grade": suggested_grade,
            "rationale": rationale,
            "note": "agent suggestion only — not a human judgment",
        }
        context["question_only_doc"] = q_only
        context["needs_xander_confirmation"] = True
        context["confirmation_reason"] = reason
        if q_only:
            context["question_only_warning"] = (
                "document body is only a question; it cannot be answer evidence"
            )
        row["review_context"] = context
        row["label_status"] = LABEL_STATUS_DRAFT
        row["relevance_grade"] = None
        row["annotation_method"] = METHOD_LLM_SUGGESTED
        row["annotator"] = ANNOTATOR
        row["reviewed_at"] = None
        row["exclusion_reason"] = None
        rows.append(row)
        batch.append(
            {
                "query_id": query_id,
                "query": str(record.get("query") or ""),
                "doc_id": str(record.get("doc_id") or ""),
                "scenario": scenario,
                "reason": reason,
                "model_suggestion": suggested_status,
                "model_grade": suggested_grade,
                "question_only_doc": q_only,
                "rationale": rationale,
            }
        )
    return rows, batch, errors


def _render_batch(batch: list[dict[str, Any]]) -> str:
    lines = [
        "# Xander 批量确认清单（2026-12-02）",
        "",
        "这些行全部仍是 `DRAFT_UNVERIFIED` + `llm_suggested` 模型候选；仓库、PR、",
        "Issue 中均未找到 Xander 的实际判定，因此**没有**人工金标，也没有正式检索分数。",
        "请逐行确认或覆盖模型建议；确认后将 `label_status` 改为 JUDGED/EXCLUDED，",
        "写入 `annotation_method=human`、`annotator=Xander`、`reviewed_at`。",
        "只有提问、没有答案的 FAQ 不能作为答案证据。",
        "",
        "| query_id | query | doc_id | 类别 | 需确认原因 | 模型建议 |",
        "|---|---|---|---|---|---|",
    ]
    for row in batch:
        suggestion = f"{row['model_suggestion']}/{row['model_grade']}"
        lines.append(
            "| {query_id} | {query} | {doc_id} | {scenario} | {reason} | {suggestion} |".format(
                **row, suggestion=suggestion
            )
        )
    lines.extend(
        [
            "",
            "## 判定口径",
            "",
            f"- `{QUESTION_ONLY}`：语料正文只有提问、没有答复，不能当答案证据；"
            "应确认 EXCLUDED 或另选有答复的文档。",
            f"- `{WEAK_OR_CLOSE}`：法规摘要只间接覆盖，或近似句式/对象不同；"
            "请确认 grade 0/1/2。",
            f"- `{NO_ANSWER_CONFIRM}`：请确认语料确无该事实（无答案时系统应拒答）。",
            "",
            "相关集未 closed 前不计算 Recall/NDCG。",
            "",
        ]
    )
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--candidates", type=Path, default=DEFAULT_CANDIDATES)
    parser.add_argument("--corpus", type=Path, default=DEFAULT_CORPUS)
    parser.add_argument("--out", type=Path, default=DEFAULT_OUT)
    parser.add_argument("--batch", type=Path, default=DEFAULT_BATCH)
    parser.add_argument("--summary", action="store_true")
    args = parser.parse_args(argv)

    candidates = _load(args.candidates)
    corpus = _load(args.corpus)
    rows, batch, errors = build(candidates, corpus)
    if errors or len(rows) != len(candidates):
        print("INCOMPLETE CANDIDATE SET:", errors, file=sys.stderr)
        return 2

    contract_errors = validate_records(
        rows,
        corpus_ids={str(doc.get("id") or "") for doc in corpus},
        expected_corpus_hash=corpus_sha256(args.corpus),
    )
    if contract_errors:
        print("CONTRACT INVALID:", contract_errors[:10], file=sys.stderr)
        return 2

    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(
        "".join(json.dumps(row, ensure_ascii=False) + "\n" for row in rows), encoding="utf-8"
    )
    args.batch.write_text(_render_batch(batch), encoding="utf-8")
    summary = {
        "output": str(args.out),
        "batch": str(args.batch),
        "schema_version": SCHEMA_VERSION,
        "rows": len(rows),
        "label_status": dict(Counter(row["label_status"] for row in rows)),
        "annotation_method": dict(Counter(row["annotation_method"] for row in rows)),
        "confirmation_reasons": dict(Counter(row["reason"] for row in batch)),
        "note": "model suggestions only; no human judgment and no retrieval score",
    }
    if args.summary:
        print(json.dumps(summary, ensure_ascii=False, indent=2))
    print(f"model candidates -> {args.out} ({len(rows)} DRAFT rows)")
    print(f"Xander batch -> {args.batch} ({len(batch)} rows)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
