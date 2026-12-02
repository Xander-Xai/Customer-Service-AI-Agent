#!/usr/bin/env python3
"""Build a *candidate* RAG review pack — never a gold set.

Why this exists
---------------
The shipped 649-query benchmark has no relevance judgements, so its Hit/MRR
numbers are not evidence. Before a human can label anything, they need a small,
concrete pack of candidate (query, document) pairs with a verbatim evidence
snippet and an explicit review question.

This generator is deliberately constrained:

* every candidate document id is looked up in the evaluated corpus;
* every ``evidence_span`` is a verbatim slice of that document's ``content``;
* every row is ``DRAFT_UNVERIFIED`` with ``annotation_method=llm_suggested``,
  ``relevance_grade=null`` and ``reviewed_at=null`` — a model candidate, not a
  judgement;
* it does **not** call a retriever, an embedding model or a provider and emits
  **no retrieval score**;
* it covers five review situations: policy, product, rewrite, near-distractor
  and no-answer.

The human reviewer turns a row into ``JUDGED`` (with a real grade and review
timestamp) or ``EXCLUDED`` / ``UNDETERMINABLE``. Until then the file is only a
review worklist.

Usage::

    python3 scripts/build_rag_review_candidates.py
    python3 scripts/build_rag_review_candidates.py --summary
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

DEFAULT_CORPUS = REPO_ROOT / "data" / "knowledge_base" / "knowledge_base_5000.jsonl"
DEFAULT_OUT = REPO_ROOT / "tests" / "eval" / "gold_labels" / "candidate_review_20261202.jsonl"
CORPUS_VERSION = "knowledge_base_5000@2026-12-02"
ANNOTATOR = "coding-agent-candidate-v1"

# (scenario, query, doc_id, review_question)
# The doc ids are real ids from knowledge_base_5000.jsonl. Evidence snippets are
# sliced verbatim from the document content at generation time.
SPECS: tuple[tuple[str, str, str, str], ...] = (
    # --- policy (售后政策 / 行业法规) ---
    (
        "policy",
        "优惠券抵扣的部分退款时会退还优惠券吗？",
        "faq_00626",
        "该文档是否直接回答退款时优惠券是否退还？给 0-3 分。",
    ),
    (
        "policy",
        "我买了两件只退一件，部分退款怎么操作？",
        "faq_00629",
        "该文档是否直接回答部分退款操作步骤？",
    ),
    (
        "policy",
        "产品用了过敏可以退吗？需要提供什么证明？",
        "faq_00631",
        "该文档是否回答过敏退货及所需证明？",
    ),
    ("policy", "快递可以放在驿站或快递柜吗？", "faq_00633", "该文档是否回答配送投放方式？"),
    ("policy", "化妆品功效宣称需要备案吗？", "scene_00961", "该法规摘要是否包含功效宣称管理条款？"),
    ("policy", "产品标签需要标注哪些内容？", "scene_00965", "该法规摘要是否回答标签标注要求？"),
    # --- product (产品介绍) ---
    (
        "product",
        "白金美白精华乳和燕麦舒缓修护霜有什么区别？",
        "faq_00003",
        "该文档是否比较这两款产品并给出适合肤质？",
    ),
    (
        "product",
        "男生混合性皮肤想去角质，有推荐吗？",
        "faq_00005",
        "该文档是否给出混合性皮肤去角质产品建议？",
    ),
    ("product", "想买一套保湿护肤套装，有什么推荐？", "faq_00007", "该文档是否给出保湿套装推荐？"),
    ("product", "新人首单有什么优惠？", "faq_00002", "该文档是否说明新人首单优惠？"),
    (
        "product",
        "炎热季节红血丝敏感，需要换什么护肤品？",
        "faq_00008",
        "该文档是否针对泛红敏感给出换品建议？",
    ),
    # --- rewrite (释义改写，查询不等于标题) ---
    (
        "rewrite",
        "面膜敷完要不要洗脸，能不能敷着睡觉？",
        "faq_01254",
        "这是标题的口语改写；该文档是否确实回答清洗与过夜问题？",
    ),
    (
        "rewrite",
        "护肤品在车里暴晒一天还能继续用吗？",
        "faq_01253",
        "该文档是否回答高温暴晒后产品能否使用？",
    ),
    (
        "rewrite",
        "过敏期间是不是所有护肤品都得停，只用清水？",
        "faq_01258",
        "该文档是否回答过敏期是否停用全部产品？",
    ),
    (
        "rewrite",
        "氨基酸保湿剂和甘油叠加会不会打架？",
        "faq_01256",
        "该文档是否回答两种成分能否同用？",
    ),
    ("rewrite", "曲酸和戊二醇一起用会不会有冲突？", "faq_01251", "该文档是否回答这两者能否同用？"),
    # --- near-distractor (标题/句式近似，但对象不同) ---
    (
        "near_distractor",
        "曲酸和戊二醇可以一起用吗？",
        "faq_01256",
        "候选文档讲的是氨基酸保湿剂+甘油，对象不同；请判定是否相关，避免近似句式误命中。",
    ),
    (
        "near_distractor",
        "燕麦舒缓修护霜适合混合性皮肤吗？",
        "faq_00005",
        "候选文档讲男生去角质推荐，未必评估该修护霜；请判定相关性。",
    ),
    (
        "near_distractor",
        "蜜白精华乳和燕麦霜的区别是什么？",
        "faq_00008",
        "候选文档讲泛红敏感换品，未必比较这两款；请判定相关性。",
    ),
    (
        "near_distractor",
        "透明质酸过敏的替代成分是什么？",
        "derm_000002",
        "候选文档可能只讲保湿机理而未讲替代方案；请核对原文证据后判定。",
    ),
    (
        "near_distractor",
        "部分退款多久到账？",
        "faq_00629",
        "候选文档只讲部分退款操作，可能不含到账时效；请判定是否相关。",
    ),
    # --- no-answer (语料不含订单级事实) ---
    (
        "no_answer",
        "订单 ORD20260101010 的退款什么时候到账？",
        "faq_00629",
        "语料是通用 FAQ，无订单级时效事实；请确认应判 EXCLUDED/UNDETERMINABLE 而非相关。",
    ),
    (
        "no_answer",
        "我的账户为什么被风控冻结？",
        "faq_00001",
        "候选文档讲优惠券叠加，不回答账户风控；请判定无答案。",
    ),
    (
        "no_answer",
        "客服工单 CS-20261202 的处理进度如何？",
        "faq_01877",
        "候选文档是通用投诉流程说明，无该工单状态；请判定无答案。",
    ),
    (
        "no_answer",
        "该地区仓库今天几点截单？",
        "faq_00628",
        "候选文档讲拆单发货，不含具体截单时间；请判定无答案。",
    ),
    (
        "no_answer",
        "退款金额 586 元的审批人是谁？",
        "faq_00631",
        "候选文档是退货证明要求，不含审批人事实；请判定无答案。",
    ),
)


def _load_corpus(path: Path) -> dict[str, dict[str, Any]]:
    docs: dict[str, dict[str, Any]] = {}
    with path.open(encoding="utf-8") as handle:
        for raw in handle:
            line = raw.strip()
            if not line:
                continue
            doc = json.loads(line)
            doc_id = str(doc.get("id") or "")
            if doc_id and doc_id not in docs:
                docs[doc_id] = doc
    return docs


def build(corpus_path: Path) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    docs = _load_corpus(corpus_path)
    corpus_hash = corpus_sha256(corpus_path)
    records: list[dict[str, Any]] = []
    missing: list[str] = []

    for index, (scenario, query, doc_id, review_question) in enumerate(SPECS, start=1):
        doc = docs.get(doc_id)
        if doc is None:
            missing.append(doc_id)
            continue
        content = str(doc.get("content") or "")
        # Verbatim slice of the candidate document, kept short enough to read.
        evidence = content[:180] if len(content) > 180 else content
        records.append(
            {
                "schema_version": SCHEMA_VERSION,
                "query_id": f"cand_{scenario}_{index:02d}",
                "query": query,
                "corpus_version": CORPUS_VERSION,
                "corpus_hash": corpus_hash,
                "doc_id": doc_id,
                "evidence_span": evidence,
                "relevance_grade": None,
                "annotator": ANNOTATOR,
                "annotation_method": METHOD_LLM_SUGGESTED,
                "reviewed_at": None,
                "label_status": LABEL_STATUS_DRAFT,
                "exclusion_reason": None,
                "derivation_rule": None,
                "review_context": {
                    "scenario": scenario,
                    "candidate_title": doc.get("title"),
                    "candidate_category": doc.get("category"),
                    "review_question": review_question,
                    "reviewer_action": (
                        "Read the evidence_span in the corpus, then set label_status=JUDGED "
                        "with relevance_grade 0-3 + annotation_method=human + reviewed_at, "
                        "or EXCLUDED / UNDETERMINABLE with exclusion_reason. "
                        "Never keep DRAFT_UNVERIFIED as a formal metric input."
                    ),
                },
            }
        )

    summary = {
        "generated": len(records),
        "requested": len(SPECS),
        "scenarios": dict(
            sorted(Counter(r["review_context"]["scenario"] for r in records).items())
        ),
        "missing_doc_ids": missing,
        "corpus_version": CORPUS_VERSION,
        "corpus_hash": corpus_hash,
        "note": "Candidates only. No retrieval or generation score is computed.",
    }
    return records, summary


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Build a RAG candidate review pack (DRAFT only).")
    parser.add_argument("--corpus", type=Path, default=DEFAULT_CORPUS)
    parser.add_argument("--out", type=Path, default=DEFAULT_OUT)
    parser.add_argument("--summary", action="store_true", help="print a summary instead of rows")
    args = parser.parse_args(argv)

    records, summary = build(args.corpus)
    corpus_docs = _load_corpus(args.corpus)
    errors = validate_records(
        records,
        corpus_ids=set(corpus_docs),
        expected_corpus_hash=corpus_sha256(args.corpus),
    )
    if errors:
        print("CANDIDATE CONTRACT INVALID:", errors[:10], file=sys.stderr)
        return 2
    if any(record["label_status"] != LABEL_STATUS_DRAFT for record in records):
        print("refusing to emit anything other than DRAFT_UNVERIFIED", file=sys.stderr)
        return 2

    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(
        "".join(json.dumps(record, ensure_ascii=False) + "\n" for record in records),
        encoding="utf-8",
    )
    if args.summary:
        print(json.dumps(summary, ensure_ascii=False, indent=2))
    print(f"candidate review pack -> {args.out} ({len(records)} DRAFT rows)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
