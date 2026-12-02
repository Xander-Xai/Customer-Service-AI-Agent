"""Small-set comparison must never turn a question-only FAQ into answer evidence."""

from __future__ import annotations

import sys
from pathlib import Path

_PROJECT_ROOT = Path(__file__).resolve().parents[2]
if str(_PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(_PROJECT_ROOT))
sys.path.insert(0, str(_PROJECT_ROOT / "scripts"))

from compare_rag_small_set import answer_supported, has_answer_body  # noqa: E402


def test_question_only_faq_has_no_answer_body():
    doc = {"id": "faq_00626", "title": "优惠券会退吗？", "content": "优惠券会退吗？"}
    assert has_answer_body(doc) is False
    doc["content"] = "优惠券会退吗？请查看售后政策。"
    assert has_answer_body(doc) is True


def test_answer_support_requires_verbatim_span_in_an_answer_bearing_document():
    question_doc = {"id": "q", "title": "退款怎么做？", "content": "退款怎么做？"}
    answer_doc = {
        "id": "a",
        "title": "退款说明",
        "content": "部分退款怎么操作？我买了两件只想退一件。请先提交售后申请。",
    }
    by_id = {"q": question_doc, "a": answer_doc}
    assert answer_supported(["q"], by_id, "退款怎么做？") is False
    assert answer_supported(["a"], by_id, "部分退款怎么操作？我买了两件只想退一件。") is True
    assert answer_supported(["a"], by_id, "不存在的原文") is False


def test_empty_top_k_is_a_refusal_not_a_hit():
    by_id = {"a": {"id": "a", "title": "说明", "content": "这是有答案的正文说明。"}}
    assert answer_supported([], by_id, "这是有答案的正文说明。") is False
