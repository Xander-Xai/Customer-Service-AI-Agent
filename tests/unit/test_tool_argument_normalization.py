"""Product/inventory argument extraction contract.

The real-provider eval showed the model sending the whole question as the
``keyword``. These tests pin the deterministic normalisation that runs at the
dispatch boundary and the inventory id resolution, without touching the model.
"""

from __future__ import annotations

import pytest

from tools.argument_normalization import normalize_product_keyword, normalize_tool_arguments
from tools.erp_tools import create_erp_tools


@pytest.mark.unit
@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("你们家这款玻尿酸保湿面膜是做什么用的？", "玻尿酸保湿面膜"),
        ("玻尿酸保湿面膜多少钱？", "玻尿酸保湿面膜"),
        ("「玫瑰水润精华液」还有多少库存？规格是什么？", "玫瑰水润精华液"),
        ("玻尿酸保湿面膜具体怎么用啊？", "玻尿酸保湿面膜"),
        ("请问视黄醇紧致晚霜适合我吗？", "视黄醇紧致晚霜"),
        ("我是混合偏干，玫瑰水润精华液适合我吗？", "玫瑰水润精华液"),
        ("我是油性，绿茶控油洁面乳适合我吗？", "绿茶控油洁面乳"),
        ("玻尿酸补水面膜（10片装）", "玻尿酸补水面膜（10片装）"),
    ],
)
def test_normalize_product_keyword_strips_question_scaffolding(raw, expected):
    assert normalize_product_keyword(raw) == expected


@pytest.mark.unit
def test_normalize_never_returns_empty_for_a_real_value():
    assert normalize_product_keyword("多少钱？") == "多少钱？"


@pytest.mark.unit
def test_normalize_tool_arguments_only_touches_product_tools():
    args = {"keyword": "玻尿酸保湿面膜多少钱？"}
    assert normalize_tool_arguments("query_product", args)["keyword"] == "玻尿酸保湿面膜"
    assert normalize_tool_arguments("query_order", args)["keyword"] == args["keyword"]
    # Input is not mutated.
    assert args["keyword"] == "玻尿酸保湿面膜多少钱？"


class _Adapter:
    def __init__(self):
        self.inventory_calls = []

    async def query_product(self, keyword):
        return [{"id": "P003", "name": "玻尿酸保湿面膜", "keyword": keyword}]

    async def query_inventory(self, product_id="", keyword=""):
        self.inventory_calls.append({"product_id": product_id, "keyword": keyword})
        return [{"product_id": product_id, "product_name": keyword, "stock": 10}]


@pytest.mark.unit
@pytest.mark.asyncio
async def test_query_inventory_resolves_product_id_from_name():
    adapter = _Adapter()
    registry = create_erp_tools(adapter)
    result = await registry.execute(
        "query_inventory", {"product_id": "", "keyword": "「玻尿酸保湿面膜」还有多少库存？"}
    )
    assert result
    assert adapter.inventory_calls == [{"product_id": "P003", "keyword": "玻尿酸保湿面膜"}]


@pytest.mark.unit
@pytest.mark.asyncio
async def test_query_inventory_without_id_or_name_does_not_scan_everything():
    adapter = _Adapter()
    registry = create_erp_tools(adapter)
    result = await registry.execute("query_inventory", {"product_id": "", "keyword": ""})
    assert "无法查询" in str(result)
    assert adapter.inventory_calls == []


@pytest.mark.unit
@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        (
            "订单ORD20260101001到哪了？顺便说说玫瑰水润精华液适合什么肤质。",
            "玫瑰水润精华液",
        ),
        (
            "订单ORD20260101003到哪了？顺便说说玻尿酸保湿面膜适合什么肤质。",
            "玻尿酸保湿面膜",
        ),
        (
            "订单ORD20260101009到哪了？顺便说说玻尿酸补水面膜（10片装）适合什么肤质。",
            "玻尿酸补水面膜（10片装）",
        ),
        ("玫瑰水润精华液的旧包装活动规则现在还生效吗", "玫瑰水润精华液"),
        ("视黄醇紧致晚霜的旧包装活动规则现在还生效吗", "视黄醇紧致晚霜"),
        (
            "哦我说的是10片装那款，玻尿酸补水面膜（10片装）",
            "玻尿酸补水面膜（10片装）",
        ),
    ],
)
def test_normalize_extracts_product_from_compound_sentences(raw, expected):
    """A multi-intent sentence must yield the product name, not the sentence.

    This is the shared root cause behind the frozen ``multi_intent_split`` and
    dev ``rag_stale_knowledge`` argument failures.
    """
    assert normalize_product_keyword(raw) == expected


@pytest.mark.unit
def test_normalize_keeps_value_when_no_product_phrase_is_confident():
    # No product token: must not invent a fragment or drop the original.
    assert normalize_product_keyword("我这里信号不好") == "我这里信号不好"


@pytest.mark.unit
@pytest.mark.parametrize(
    ("tool", "raw_args", "text", "expected_order"),
    [
        (
            "query_order",
            {"order_id": "ORD20260101025"},
            "不好意思说错了，是ORD20260101009能退吗？",
            "ORD20260101009",
        ),
        (
            "staging_refund",
            {"order_id": "ORD20260101010", "amount": 586},
            "等一下，改成退订单ORD20260101011，金额按那笔订单算。",
            "ORD20260101011",
        ),
        ("query_order", {"order_id": "ORD20260101025"}, "ORD20260101025能退吗？", "ORD20260101025"),
    ],
)
def test_correction_overrides_a_stale_order_id(tool, raw_args, text, expected_order):
    from tools.argument_normalization import normalize_order_arguments

    result = normalize_order_arguments(tool, raw_args, text)
    assert result["order_id"] == expected_order


@pytest.mark.unit
def test_correction_does_not_touch_non_order_tools():
    from tools.argument_normalization import normalize_order_arguments

    args = {"keyword": "面膜"}
    assert normalize_order_arguments("query_product", args, "不是X是ORD20260101009") == args


@pytest.mark.unit
@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("想入手玫瑰水润精华液，有什么建议吗？", "玫瑰水润精华液"),
        ("准备买一款玻尿酸保湿面膜", "玻尿酸保湿面膜"),
    ],
)
def test_normalize_strips_purchase_intent_fillers(raw, expected):
    assert normalize_product_keyword(raw) == expected
