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
    r"这支|这件|这种|一款|一件|一支|一瓶|该产品|此产品|想入手|想买|打算买|准备买|想购入|想买一款|准备入手)\s*"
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

#: Clause separators / discourse connectors that join an unrelated intent to a
#: product question ("订单 X 到哪了？顺便说说 Y 适合什么肤质").
_CLAUSE_SPLIT_RE = re.compile(
    r"[？?！!。.，,、;；\n]|顺便说说|顺便问|顺便|另外|还有|同时|并且|以及"
)
_LEADING_FILLER_RE = re.compile(
    r"^(?:哦|嗯|啊|那|就是|我说的是|我想问的是|我想知道|想问一下|问一下|"
    r"你帮我看看|帮我看看|看看|说说|我想问|我想|麻烦|请问|随意说说)\s*"
)

#: Tokens that strongly indicate a cosmetic product name. Used to choose the
#: product fragment from a compound sentence, never to invent one.
_PRODUCT_HINT_RE = re.compile(
    r"面膜|精华|洁面|面霜|眼霜|晚霜|修护水|化妆水|爽肤水|卸妆|防晒|凝胶|乳液|喷雾|"
    r"套装|片装|原液|安瓶|精油|洗发|沐浴|身体乳|护手霜|唇膏|泥膜|洁面乳|"
    r"水|霜|乳|膏|露|液|油"
)

#: Tokens that prove a candidate clause is *not* a product name.
_NON_PRODUCT_RE = re.compile(
    r"订单|ORD\d|物流|快递|到哪|规则|活动|包装|价格|多少钱|怎么|如何|适合|"
    r"吗|呢|吧|我说|查询|查一下|帮我|请问|生效|旧包装|新包装|"
    r"的|做什么|作用|干什么|具体|一般|到底|大概|通常"
)

#: A clause tail such as "的旧包装活动规则现在还生效吗" is a predicate, not the
#: product name; cut the product fragment before the first "的".
_CLAUSE_TAIL_RE = re.compile(r"的")


def _product_candidates(text: str) -> list[str]:
    candidates: list[str] = []
    for segment in _CLAUSE_SPLIT_RE.split(text):
        cleaned = _LEADING_FILLER_RE.sub("", (segment or "").strip()).strip()
        previous = None
        while cleaned and cleaned != previous:
            previous = cleaned
            cleaned = _LEADING_RE.sub("", cleaned).strip()
        if not cleaned:
            continue
        candidates.append(cleaned)
        for match in re.finditer(
            r"适合|多少钱|怎么用|怎么|好用|有没有|有货|库存|价格|成分|功效|规则|活动|包装|吗|呢|吧",
            cleaned,
        ):
            if match.start() > 0:
                candidates.append(cleaned[: match.start()].strip())
        if "的" in cleaned:
            head = cleaned.split("的", 1)[0].strip()
            if head:
                candidates.append(head)
    return candidates


def _extract_product_phrase(value: str) -> str | None:
    """Return the most product-like fragment of a compound query, or ``None``.

    The ERP adapter matches product names by substring, so the *retrieval* often
    happens to work even when the model sends the whole sentence. The defect is
    that the executed/recorded business argument is wrong. This extractor picks
    the fragment that contains a product-name token and no question/order
    vocabulary; it never fabricates a name, and returns ``None`` (keeping the
    existing value) when no confident fragment exists.
    """
    best: tuple[int, str] | None = None
    for candidate in _product_candidates(value):
        candidate = candidate.strip("「」『』\"'“”‘’ ")
        candidate = _TERMINAL_PUNCT_RE.sub("", candidate).strip()
        if len(candidate) < 2 or not _PRODUCT_HINT_RE.search(candidate):
            continue
        if _NON_PRODUCT_RE.search(candidate):
            continue
        # Prefer the longest product-like fragment (a full name over a suffix).
        score = len(candidate)
        if best is None or score > best[0]:
            best = (score, candidate)
    return best[1] if best else None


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

    # A compound sentence ("订单…到哪了？顺便说说玫瑰水润精华液适合什么肤质")
    # or a predicate tail ("玫瑰水润精华液的旧包装活动规则…") still carries a
    # full product name. Prefer that extracted fragment when it is a genuine
    # product phrase; otherwise keep the narrowly stripped value.
    extracted = _extract_product_phrase(original)
    if extracted and extracted != text:
        return extracted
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


#: A user correction ("不是 X，是 Y") overrides a business identifier the model
#: may have carried over from the previous turn.
_CORRECTION_RE = re.compile(r"改成|换成|不是|不对|说错|更正|纠正|改为|应该是|我是说|指的是")
_ORDER_ID_RE = re.compile(r"ORD\d+")


def normalize_order_arguments(tool_name: str, arguments: Any, user_text: str | None) -> Any:
    """Rewrite a stale ``order_id`` to the one the user just corrected to.

    Identity/authorization is unaffected: this only chooses *which* resource id
    to look up, and the ERP authorization boundary still enforces ownership. It
    never invents an id — when the latest turn contains no correction or no
    order id, the arguments are returned unchanged.
    """
    order_tools = {
        "query_order",
        "staging_refund",
        "staging_readonly_lookup",
        "staging_order_change",
    }
    if tool_name not in order_tools or not isinstance(arguments, dict):
        return arguments
    current = arguments.get("order_id")
    if not isinstance(current, str) or not current:
        return arguments
    text = user_text or ""
    if not _CORRECTION_RE.search(text):
        return arguments
    ids = _ORDER_ID_RE.findall(text)
    if not ids:
        return arguments
    corrected = ids[-1]
    if corrected == current:
        return arguments
    updated = dict(arguments)
    updated["order_id"] = corrected
    return updated


__all__ += ["normalize_order_arguments"]
