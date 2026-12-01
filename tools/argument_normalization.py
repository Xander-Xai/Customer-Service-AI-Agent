"""Deterministic normalisation of LLM tool arguments at the dispatch boundary.

The real-provider evaluation showed the model sending the whole user sentence
as the ``keyword`` for ``query_product`` / ``query_inventory`` (for example
``"你们家这款玻尿酸保湿面膜是做什么用的？"``). The ERP adapter does substring
matching, so the answer happened to be right, but the executed business
argument was the sentence rather than the product name — a real parameter
extraction defect.

This module removes the *plumbing* around a product name (politeness, question
scaffolding, surrounding quotes). It never invents a value: if stripping would
leave nothing, the original value is kept. It is deliberately narrow and only
applied to the product/inventory query tools.
"""

from __future__ import annotations

import re
from typing import Any

#: Leading conversational padding that is never part of a product name.
_LEADING_RE = re.compile(
    r"^(?:请问|麻烦|劳驾|帮我|帮忙|我想|想问|我想问|想咨询|咨询一下|了解一下|"
    r"你们家这款|你们家这个|你们家的|咱们家这款|咱们家|这款|这个|那款|那个|"
    r"这支|这件|这种|该产品|此产品)\s*"
)

#: A leading self-description clause ("我是混合偏干，…") is context, not a
#: product name. Only strip it when it is a separate clause before a comma.
_LEADING_CLAUSE_RE = re.compile(r"^(?:我(?:是|属于|的肤质是|皮肤是)[^，,。！？?]*[，,。]\s*)+")

#: Trailing question scaffolding. Applied repeatedly so "…还有多少库存？规格是什么？"
#: loses both tails.
_TRAILING_RE = re.compile(
    r"(?:"
    r"是做什么用的|有什么作用|有什么用|是什么|"
    r"多少钱|价格是多少|价格多少|售价多少|"
    r"具体怎么用|怎么用|如何使用|使用方法|用法|使用步骤|"
    r"还有多少库存|库存还有多少|库存多少|有多少库存|有没有货|有货吗|"
    r"规格是什么|什么规格|规格多少|"
    r"保质期多久|保质期多长时间|应该怎么存放|怎么存放|如何存放|"
    r"适合我吗|适合我么|适合么|适合吗|"
    r"好不好|怎么样|如何"
    r")[啊呀呢吧哦]*[？?！!。.，,、;；\s]*$"
)

#: Surrounding quotation marks (not the full-width parentheses used by product
#: names such as "玻尿酸补水面膜（10片装）").
_WRAP_RE = re.compile(r"^[「『\"'“”‘’](.*)[」』\"'“”‘’]$")

_TERMINAL_PUNCT_RE = re.compile(r"[？?！!。.，,、;；\s]+$")


def normalize_product_keyword(value: Any) -> str:
    """Return the bare product-name keyword, or the original if nothing remains."""
    if not isinstance(value, str):
        return "" if value is None else str(value)
    original = value.strip()
    if not original:
        return ""

    text = original
    # Alternate quote/leading/trailing stripping until stable: a wrapped name
    # followed by a question ("「X」还有多少库存？") only becomes a bare name
    # after the tail is gone and the quotes can be matched.
    for _ in range(6):
        previous = text
        match = _WRAP_RE.match(text)
        if match:
            text = match.group(1).strip()
        text = _LEADING_CLAUSE_RE.sub("", text).strip()
        text = _LEADING_RE.sub("", text).strip()
        text = _TRAILING_RE.sub("", text).strip()
        text = _TERMINAL_PUNCT_RE.sub("", text).strip()
        if text == previous:
            break

    # Never turn a real value into an empty one.
    if len(text) < 2:
        return original
    return text


def normalize_tool_arguments(tool_name: str, arguments: dict[str, Any]) -> dict[str, Any]:
    """Normalise the arguments of a product/inventory query without mutating input.

    Other tools are returned unchanged (as a shallow copy) so callers can use
    the result unconditionally at the dispatch boundary.
    """
    if not isinstance(arguments, dict):
        return arguments
    if tool_name not in {"query_product", "query_inventory"}:
        return arguments
    normalized = dict(arguments)
    if "keyword" in normalized:
        normalized["keyword"] = normalize_product_keyword(normalized.get("keyword"))
    return normalized


__all__ = ["normalize_product_keyword", "normalize_tool_arguments"]
