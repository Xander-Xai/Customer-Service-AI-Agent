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
