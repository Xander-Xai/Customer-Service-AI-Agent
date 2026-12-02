"""Auto-scored RAG labels must stay model candidates, never fabricated human gold."""

from __future__ import annotations

import json
import sys
from collections import Counter
from pathlib import Path
from typing import Any

_PROJECT_ROOT = Path(__file__).resolve().parents[2]
if str(_PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(_PROJECT_ROOT))
sys.path.insert(0, str(_PROJECT_ROOT / "scripts"))

from gold_label_contract import (  # noqa: E402
    LABEL_STATUS_DRAFT,
    METHOD_LLM_SUGGESTED,
    validate_records,
)
from prepare_rag_xander_batch import (  # noqa: E402
    QUESTION_ONLY,
    WEAK_OR_CLOSE,
    build,
    is_question_only,
)

_LABELS = _PROJECT_ROOT / "tests" / "eval" / "gold_labels"
_CANDIDATES = _LABELS / "candidate_review_20261202.jsonl"
_AUTO = _LABELS / "auto_scored_candidates_20261202.jsonl"
_ANSWER_BEARING_DOCS = {"scene_00961", "scene_00965", "derm_000002"}


def _load(path: Path) -> list[dict]:
    return [
        json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()
    ]


def _synthetic_corpus(candidates: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """A tiny corpus with the same ids, so tests never need the 5000-doc file.

    The shipped 5000-doc corpus is a local/generated artifact and is absent from
    a clean CI checkout. These tests exercise label provenance and the
    question-only rule, so a synthetic corpus with the same document ids is the
    correct input — and it keeps the test hermetic.
    """
    corpus: list[dict[str, Any]] = []
    for row in candidates:
        span = str(row.get("evidence_span") or "")
        doc_id = str(row.get("doc_id") or "")
        content = span
        if doc_id in _ANSWER_BEARING_DOCS:
            content = f"{span} 本条文档另含答复正文，可用于相关性判定。"
        corpus.append({"id": doc_id, "title": span, "content": content})
    return corpus


def test_candidate_pack_stays_draft_as_audit_trail():
    candidates = _load(_CANDIDATES)
    assert len(candidates) == 26
    assert all(row["label_status"] == LABEL_STATUS_DRAFT for row in candidates)
    assert all(row["annotation_method"] == METHOD_LLM_SUGGESTED for row in candidates)


def test_auto_scored_file_is_contract_valid_and_never_claims_human_review():
    candidates = _load(_CANDIDATES)
    auto = _load(_AUTO)
    assert {row["query_id"] for row in auto} == {row["query_id"] for row in candidates}

    corpus = _synthetic_corpus(candidates)
    errors = validate_records(auto, corpus_ids={str(doc["id"]) for doc in corpus})
    assert errors == []

    assert Counter(row["label_status"] for row in auto) == {LABEL_STATUS_DRAFT: 26}
    assert Counter(row["annotation_method"] for row in auto) == {METHOD_LLM_SUGGESTED: 26}
    for row in auto:
        assert row["relevance_grade"] is None
        assert row["reviewed_at"] is None
        assert row["annotator"] != "Xander"
        assert "model_suggestion" in row["review_context"]


def test_question_only_faqs_are_flagged_and_never_answer_evidence():
    candidates = _load(_CANDIDATES)
    corpus = _synthetic_corpus(candidates)
    by_id = {str(doc["id"]): doc for doc in corpus}
    auto, _, errors = build(candidates, corpus)
    assert errors == []
    flagged = [row for row in auto if row["review_context"]["question_only_doc"]]
    assert len(flagged) == 23
    for row in flagged:
        assert row["review_context"]["confirmation_reason"] == QUESTION_ONLY
        assert is_question_only(by_id[row["doc_id"]])
        assert row["relevance_grade"] is None


def test_batch_covers_every_ambiguous_row_without_promoting_grades():
    candidates = _load(_CANDIDATES)
    corpus = _synthetic_corpus(candidates)
    auto, batch, errors = build(candidates, corpus)
    assert errors == []
    assert len(auto) == len(batch) == 26
    reasons = Counter(row["reason"] for row in batch)
    assert reasons == {QUESTION_ONLY: 23, WEAK_OR_CLOSE: 3}
    assert all(row["review_context"]["needs_xander_confirmation"] for row in auto)
