"""Auto-scored RAG labels must stay model candidates, never fabricated human gold."""

from __future__ import annotations

import json
import sys
from collections import Counter
from pathlib import Path

_PROJECT_ROOT = Path(__file__).resolve().parents[2]
if str(_PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(_PROJECT_ROOT))
sys.path.insert(0, str(_PROJECT_ROOT / "scripts"))

from gold_label_contract import (  # noqa: E402
    LABEL_STATUS_DRAFT,
    METHOD_LLM_SUGGESTED,
    corpus_sha256,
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
_CORPUS = _PROJECT_ROOT / "data" / "knowledge_base" / "knowledge_base_5000.jsonl"


def _load(path: Path) -> list[dict]:
    return [
        json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()
    ]


def test_candidate_pack_stays_draft_as_audit_trail():
    candidates = _load(_CANDIDATES)
    assert len(candidates) == 26
    assert all(row["label_status"] == LABEL_STATUS_DRAFT for row in candidates)
    assert all(row["annotation_method"] == METHOD_LLM_SUGGESTED for row in candidates)


def test_auto_scored_file_is_contract_valid_and_never_claims_human_review():
    candidates = _load(_CANDIDATES)
    auto = _load(_AUTO)
    assert {row["query_id"] for row in auto} == {row["query_id"] for row in candidates}

    corpus_docs = _load(_CORPUS)
    errors = validate_records(
        auto,
        corpus_ids={str(doc["id"]) for doc in corpus_docs},
        expected_corpus_hash=corpus_sha256(_CORPUS),
    )
    assert errors == []

    assert Counter(row["label_status"] for row in auto) == {LABEL_STATUS_DRAFT: 26}
    assert Counter(row["annotation_method"] for row in auto) == {METHOD_LLM_SUGGESTED: 26}
    for row in auto:
        assert row["relevance_grade"] is None
        assert row["reviewed_at"] is None
        assert row["annotator"] != "Xander"
        assert "model_suggestion" in row["review_context"]


def test_question_only_faqs_are_flagged_and_never_answer_evidence():
    corpus_docs = _load(_CORPUS)
    by_id = {str(doc["id"]): doc for doc in corpus_docs}
    auto = _load(_AUTO)
    flagged = [row for row in auto if row["review_context"]["question_only_doc"]]
    assert len(flagged) == 23
    for row in flagged:
        assert row["review_context"]["confirmation_reason"] == QUESTION_ONLY
        doc = by_id[row["doc_id"]]
        assert is_question_only(doc)
        assert doc["content"].strip() == doc["title"].strip()
        assert row["relevance_grade"] is None


def test_batch_covers_every_ambiguous_row_without_promoting_grades():
    candidates = _load(_CANDIDATES)
    corpus_docs = _load(_CORPUS)
    auto, batch, errors = build(candidates, corpus_docs)
    assert errors == []
    assert len(auto) == len(batch) == 26
    reasons = Counter(row["reason"] for row in batch)
    assert reasons == {QUESTION_ONLY: 23, WEAK_OR_CLOSE: 3}
    assert all(row["review_context"]["needs_xander_confirmation"] for row in auto)
