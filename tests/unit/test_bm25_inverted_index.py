"""BM25 inverted posting list, Top-K heap, and tombstone lifecycle tests."""

from __future__ import annotations

import math
from collections import Counter

import pytest

from rag.bm25_retriever import BM25Retriever


def _reference_bm25(
    docs: list[tuple[str, str, dict]],
    query: str,
    k1: float = 1.5,
    b: float = 0.75,
) -> list[tuple[str, float]]:
    tokenized = []
    for doc_id, content, _meta in docs:
        tokens = BM25Retriever._tokenize(content)
        if tokens:
            tokenized.append((doc_id, tokens))

    n_docs = len(tokenized)
    if n_docs == 0:
        return []

    avg_dl = sum(len(tokens) for _doc_id, tokens in tokenized) / n_docs
    df = Counter()
    for _doc_id, tokens in tokenized:
        for term in set(tokens):
            df[term] += 1

    query_tokens = BM25Retriever._tokenize(query)
    scored: list[tuple[str, float]] = []
    for doc_id, tokens in tokenized:
        tf = Counter(tokens)
        dl = len(tokens)
        score = 0.0
        for term in query_tokens:
            freq = tf.get(term, 0)
            if freq == 0:
                continue
            idf = math.log((n_docs - df[term] + 0.5) / (df[term] + 0.5) + 1)
            tf_norm = (freq * (k1 + 1)) / (freq + k1 * (1 - b + b * dl / max(avg_dl, 1)))
            score += idf * tf_norm
        if score > 0:
            scored.append((doc_id, round(score, 4)))

    scored.sort(key=lambda item: item[1], reverse=True)
    return scored


def test_exact_score_parity_with_bruteforce_reference_including_duplicate_query_terms():
    retriever = BM25Retriever()
    docs = [
        ("d0", "alpha alpha beta gamma", {"rank": 0}),
        ("d1", "alpha beta beta beta delta", {"rank": 1}),
        ("d2", "gamma delta epsilon epsilon epsilon", {"rank": 2}),
        ("d3", "zeta eta theta", {"rank": 3}),
        ("d4", "alpha gamma gamma beta delta epsilon", {"rank": 4}),
    ]
    retriever.add_documents(
        [content for _doc_id, content, _meta in docs],
        collection="c",
        ids=[doc_id for doc_id, _content, _meta in docs],
        metadatas=[meta for _doc_id, _content, meta in docs],
    )

    for query in ("alpha alpha beta gamma", "beta beta beta", "gamma delta gamma"):
        expected = _reference_bm25(docs, query)
        results = retriever.search(query, top_k=10, collection="c")
        assert [(r["id"], r["bm25_score"]) for r in results] == expected


def test_duplicate_query_terms_preserve_multiplicity():
    retriever = BM25Retriever()
    retriever.add_documents(
        ["alpha beta alpha", "beta gamma"],
        collection="c",
        ids=["d0", "d1"],
        metadatas=[{"tag": "zero"}, {"tag": "one"}],
    )
    single = retriever.search("alpha", top_k=2, collection="c")[0]["bm25_score"]
    doubled = retriever.search("alpha alpha", top_k=2, collection="c")[0]["bm25_score"]
    assert doubled == pytest.approx(single * 2, abs=1e-4)


def test_posting_list_restricts_candidates_to_matching_docs():
    retriever = BM25Retriever()
    retriever.add_documents(
        ["alpha alpha beta", "beta gamma", "delta"],
        collection="c",
        ids=["d0", "d1", "d2"],
        metadatas=[{"tag": "d0"}, {"tag": "d1"}, {"tag": "d2"}],
    )

    assert hasattr(retriever, "_postings")
    postings = retriever._postings["c"]
    assert postings["alpha"] == {0: 2}
    assert postings["gamma"] == {1: 1}
    assert 2 not in postings["alpha"]
    assert 0 not in postings["gamma"]

    seen_metadata = []

    def predicate(meta: dict) -> bool:
        seen_metadata.append(meta)
        return True

    results = retriever.search("gamma", top_k=5, collection="c", metadata_filter=predicate)
    assert [r["id"] for r in results] == ["d1"]
    assert seen_metadata == [{"tag": "d1"}]


def test_metadata_filter_is_applied_before_top_k_truncation():
    retriever = BM25Retriever()
    retriever.add_documents(
        ["退货 退货 退货", "退货 规则"],
        collection="faq",
        ids=["high", "valid"],
        metadatas=[{"scene": "售后支持"}, {"scene": "售前咨询"}],
    )

    assert [r["id"] for r in retriever.search("退货", top_k=1, collection="faq")] == ["high"]
    filtered = retriever.search(
        "退货",
        top_k=1,
        collection="faq",
        metadata_filter=lambda m: m.get("scene") == "售前咨询",
    )
    assert [r["id"] for r in filtered] == ["valid"]


def test_remove_documents_updates_df_avg_dl_sizes_and_search_results():
    retriever = BM25Retriever()
    retriever.add_documents(
        ["alpha beta", "beta gamma gamma", "delta"],
        collection="c",
        ids=["d0", "d1", "d2"],
        metadatas=[{"n": 0}, {"n": 1}, {"n": 2}],
    )
    retriever.add_documents(["other"], collection="other", ids=["o0"])

    assert retriever.collection_size("c") == 3
    assert retriever.total_documents() == 4

    assert retriever.remove_documents("c", ["d1", "missing"]) == 1
    assert retriever.remove_documents("c", ["missing"]) == 0
    assert retriever.remove_documents("unknown-collection", ["d0"]) == 0

    assert retriever.collection_size("c") == 2
    assert retriever.total_documents() == 3
    df = retriever._term_doc_freq["c"]
    assert df.get("gamma", 0) == 0
    assert df["beta"] == 1
    assert df["alpha"] == 1
    assert df["delta"] == 1
    assert retriever._avg_dl["c"] == pytest.approx(1.5)
    assert retriever.search("gamma", top_k=5, collection="c") == []
    assert [r["id"] for r in retriever.search("beta", top_k=5, collection="c")] == ["d0"]

    assert retriever.remove_documents("c", ["d0", "d2"]) == 2
    assert retriever.collection_size("c") == 0
    assert retriever.total_documents() == 1
    assert retriever._avg_dl["c"] == 0.0
    assert retriever.search("beta", top_k=5, collection="c") == []
    assert retriever._docs["c"] == []
    assert retriever._postings["c"] == {}

    retriever.add_documents(["newalpha"], collection="c", ids=["d3"])
    assert retriever.collection_size("c") == 1
    assert [r["id"] for r in retriever.search("newalpha", collection="c")] == ["d3"]


def test_compaction_after_heavy_deletions_preserves_docs_and_allows_more_adds():
    retriever = BM25Retriever()
    docs = [f"term{i} shared" for i in range(8)]
    ids = [f"d{i}" for i in range(8)]
    metas = [{"i": i} for i in range(8)]
    retriever.add_documents(docs, collection="c", ids=ids, metadatas=metas)

    assert retriever.remove_documents("c", ids[:5]) == 5
    assert retriever.collection_size("c") == 3
    assert retriever._tombstones["c"] == 0
    assert len(retriever._docs["c"]) == 3
    assert all(slot is not None for slot in retriever._docs["c"])
    assert set(retriever._postings["c"]["shared"].keys()) == {0, 1, 2}

    survivors = [(ids[i], docs[i], metas[i]) for i in range(5, 8)]
    fresh = BM25Retriever()
    fresh.add_documents(
        [content for _doc_id, content, _meta in survivors],
        collection="c",
        ids=[doc_id for doc_id, _content, _meta in survivors],
        metadatas=[meta for _doc_id, _content, meta in survivors],
    )
    expected = fresh.search("shared", top_k=10, collection="c")
    actual = retriever.search("shared", top_k=10, collection="c")
    assert actual == expected
    assert {r["id"] for r in actual} == {"d5", "d6", "d7"}
    assert {r["id"]: r["metadata"] for r in actual} == {
        "d5": {"i": 5},
        "d6": {"i": 6},
        "d7": {"i": 7},
    }

    retriever.add_documents(["newterm shared"], collection="c", ids=["d8"], metadatas=[{"i": 8}])
    assert retriever.collection_size("c") == 4
    assert [r["id"] for r in retriever.search("newterm", collection="c")] == ["d8"]
    again = retriever.search("shared", top_k=10, collection="c")
    assert "d8" in {r["id"] for r in again}


def test_upsert_documents_replaces_content_and_metadata_without_duplicates():
    retriever = BM25Retriever()
    retriever.add_documents(
        ["alpha", "beta"],
        collection="c",
        ids=["d0", "d1"],
        metadatas=[{"v": 0}, {"v": 1}],
    )

    retriever.upsert_documents(
        ["gamma gamma"],
        collection="c",
        ids=["d0"],
        metadatas=[{"v": 99}],
    )
    assert retriever.collection_size("c") == 2
    assert retriever.total_documents() == 2
    hits = retriever.search("gamma", top_k=5, collection="c")
    assert len(hits) == 1
    assert hits[0]["id"] == "d0"
    assert hits[0]["content"] == "gamma gamma"
    assert hits[0]["metadata"] == {"v": 99}
    assert retriever.search("alpha", top_k=5, collection="c") == []
    assert retriever._term_doc_freq["c"].get("alpha", 0) == 0
    assert retriever._term_doc_freq["c"]["gamma"] == 1

    retriever.upsert_documents(["delta"], collection="c", ids=["d2"], metadatas=[{"v": 2}])
    assert retriever.collection_size("c") == 3
    assert [r["id"] for r in retriever.search("delta", collection="c")] == ["d2"]


def test_empty_query_unknown_collection_and_nonpositive_top_k_return_empty():
    retriever = BM25Retriever()
    assert retriever.search("") == []
    assert retriever.search("   ") == []
    assert retriever.search("alpha", collection="missing") == []
    assert retriever.remove_documents("missing", ["x"]) == 0

    retriever.add_documents(
        ["alpha beta", "alpha gamma", "alpha delta"],
        collection="c",
        ids=["d0", "d1", "d2"],
    )
    assert retriever.search("alpha", top_k=0, collection="c") == []
    assert retriever.search("alpha", top_k=-1, collection="c") == []
    assert retriever.search("alpha", top_k=0) == []
    assert retriever.search("alpha", top_k=-5) == []
    assert len(retriever.search("alpha", top_k=2, collection="c")) == 2


def test_strict_false_truncation_when_ids_or_metadatas_are_shorter_than_documents():
    by_ids = BM25Retriever()
    by_ids.add_documents(
        ["alpha", "beta gamma", "delta", "epsilon"],
        collection="c",
        ids=["a", "b"],
    )
    assert by_ids.collection_size("c") == 2
    assert [r["id"] for r in by_ids.search("alpha", collection="c")] == ["a"]
    assert by_ids.search("delta", collection="c") == []

    by_metadatas = BM25Retriever()
    by_metadatas.add_documents(
        ["alpha", "beta", "delta"],
        collection="c",
        ids=["a", "b", "d"],
        metadatas=[{"m": 1}],
    )
    assert by_metadatas.collection_size("c") == 1
    hit = by_metadatas.search("alpha", collection="c")[0]
    assert hit["id"] == "a"
    assert hit["metadata"] == {"m": 1}
    assert by_metadatas.search("beta", collection="c") == []

    generated_ids = BM25Retriever()
    generated_ids.add_documents(
        ["alpha", "beta", "delta"],
        collection="c",
        metadatas=[{"m": 1}, {"m": 2}],
    )
    assert generated_ids.collection_size("c") == 2
