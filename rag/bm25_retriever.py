"""
BM25 检索器（internal feature milestone: hybrid retrieval）
内存倒排索引，支持中文分词，用于混合检索的 BM25 词法通道。

（BM25Reranker 已移除——历史变更，生产环境始终使用 ApiReranker）

使用方式：
    retriever = BM25Retriever()
    retriever.add_documents(docs, collection="product_knowledge")
    results = retriever.search("烟酰胺 精华", top_k=3)
"""

import heapq
import math
import re
from collections import Counter
from collections.abc import Callable
from typing import Any

from core.logger import get_logger

logger = get_logger("rag.bm25_retriever")


class BM25Retriever:
    """基于 BM25 的文档检索器，维护内存倒排索引。"""

    # BM25 参数（标准值）
    K1 = 1.5
    B = 0.75

    def __init__(self):
        # 索引结构：按 collection 分桶
        # _docs[collection][doc_idx] = (doc_id, content, metadata) | None (tombstone)
        self._docs: dict[str, list[tuple[str, str, dict] | None]] = {}

        # _postings[collection][term] = {doc_idx: tf}
        self._postings: dict[str, dict[str, dict[int, int]]] = {}

        # _doc_id_to_idx[collection][doc_id] = 活跃 slot 索引列表
        self._doc_id_to_idx: dict[str, dict[str, list[int]]] = {}

        # _term_doc_freq[collection][term] = 出现该 term 的文档数 (DF)
        self._term_doc_freq: dict[str, Counter] = {}

        # _doc_term_count[collection][doc_idx] = 该文档的 term 总数 (dl)
        self._doc_term_count: dict[str, list[int]] = {}

        # _doc_term_freq[collection][doc_idx][term] = 该文档中 term 出现次数 (TF)
        self._doc_term_freq: dict[str, list[Counter]] = {}

        # 活跃文档总数（用于 IDF 计算）
        self._total_docs: dict[str, int] = {}

        # 活跃文档的 term 总数（用于 O(1) 计算 avg_dl）
        self._total_terms: dict[str, int] = {}

        # 墓碑槽位数量
        self._tombstones: dict[str, int] = {}

        # 平均文档长度（用于长度归一化）
        self._avg_dl: dict[str, float] = {}

    # ---- 公共 API ----

    def add_documents(
        self,
        documents: list[str],
        collection: str = "default",
        ids: list[str] | None = None,
        metadatas: list[dict] | None = None,
    ) -> None:
        """批量添加文档到 BM25 索引。

        Args:
            documents: 文档内容列表
            collection: 所属集合名称
            ids: 文档 ID 列表（可选，自动生成）
            metadatas: 元数据列表（可选）
        """
        if not documents:
            return
        if ids is None:
            ids = [f"bm25_{collection}_{i}" for i in range(len(documents))]
        if metadatas is None:
            metadatas = [{}] * len(documents)

        if collection not in self._docs:
            self._docs[collection] = []
            self._postings[collection] = {}
            self._doc_id_to_idx[collection] = {}
            self._term_doc_freq[collection] = Counter()
            self._doc_term_count[collection] = []
            self._doc_term_freq[collection] = []
            self._total_docs[collection] = 0
            self._total_terms[collection] = 0
            self._tombstones[collection] = 0
            self._avg_dl[collection] = 0.0

        docs = self._docs[collection]
        postings = self._postings[collection]
        doc_id_to_idx = self._doc_id_to_idx[collection]
        term_doc_freq = self._term_doc_freq[collection]

        # Preserve historical behavior: if a caller passes a shorter ids /
        # metadatas list, the extra documents are silently truncated (explicit
        # strict=False rather than introducing a new runtime error).
        for doc_id, content, meta in zip(ids, documents, metadatas, strict=False):
            tokens = self._tokenize(content)
            if not tokens:
                continue
            doc_idx = len(docs)
            docs.append((doc_id, content, meta))

            tf_counter = Counter(tokens)
            self._doc_term_freq[collection].append(tf_counter)
            self._doc_term_count[collection].append(len(tokens))

            for term, tf in tf_counter.items():
                postings.setdefault(term, {})[doc_idx] = tf
                term_doc_freq[term] += 1

            doc_id_to_idx.setdefault(doc_id, []).append(doc_idx)
            self._total_docs[collection] += 1
            self._total_terms[collection] += len(tokens)

        self._avg_dl[collection] = self._total_terms[collection] / max(
            self._total_docs[collection], 1
        )

        logger.debug(
            f"BM25 索引更新: collection={collection} "
            f"docs={self._total_docs[collection]} "
            f"avg_dl={self._avg_dl[collection]:.1f}"
        )

    def search(
        self,
        query: str,
        top_k: int = 5,
        collection: str | None = None,
        *,
        metadata_filter: Callable[[dict[str, Any]], bool] | None = None,
    ) -> list[dict[str, Any]]:
        """BM25 检索入口。

        Args:
            query: 查询文本
            top_k: 返回结果数
            collection: 限定 collection（None 则搜所有集合）
            metadata_filter: 可选的 payload 谓词。谓词在 **每个 collection
                截断到 top_k 之前** 应用，与 dense 通道的 filter-before-limit
                语义一致；否则高分但被过滤的文档会挤掉真正匹配的候选。

        Returns:
            结果列表，每项含 id/content/metadata/bm25_score
        """
        if top_k <= 0:
            return []
        query_tokens = self._tokenize(query)
        if not query_tokens:
            return []

        if collection is not None:
            collections = [collection] if collection in self._docs else []
        else:
            collections = list(self._docs.keys())

        if not collections:
            return []

        all_results: list[dict[str, Any]] = []
        for coll in collections:
            results = self._search_collection(query_tokens, coll, top_k, metadata_filter)
            # 标记来源 collection
            for r in results:
                r["_collection"] = coll
            all_results.extend(results)

        # 全局按 BM25 分数降序
        all_results.sort(key=lambda r: r.get("bm25_score", 0), reverse=True)
        return all_results[:top_k]

    def get_collection_names(self) -> list[str]:
        """返回已索引的 collection 列表"""
        return list(self._docs.keys())

    def collection_size(self, collection: str) -> int:
        """指定 collection 的文档数"""
        return self._total_docs.get(collection, 0)

    def total_documents(self) -> int:
        return sum(self._total_docs.values())

    def remove_documents(self, collection: str, ids: list[str]) -> int:
        if not ids or collection not in self._docs:
            return 0
        docs = self._docs[collection]
        doc_id_to_idx = self._doc_id_to_idx[collection]
        postings = self._postings[collection]
        term_doc_freq = self._term_doc_freq[collection]

        target_indices: list[int] = []
        for doc_id in set(ids):
            target_indices.extend(doc_id_to_idx.get(doc_id, ()))
        active_targets = [idx for idx in target_indices if docs[idx] is not None]
        if not active_targets:
            return 0

        for doc_idx in active_targets:
            doc_id, _, _ = docs[doc_idx]
            ids_for_doc = doc_id_to_idx.get(doc_id)
            if ids_for_doc is not None:
                if doc_idx in ids_for_doc:
                    ids_for_doc.remove(doc_idx)
                if not ids_for_doc:
                    doc_id_to_idx.pop(doc_id, None)
            docs[doc_idx] = None

            term_count = self._doc_term_count[collection][doc_idx]
            self._total_terms[collection] -= term_count
            self._doc_term_count[collection][doc_idx] = 0
            tf_counter = self._doc_term_freq[collection][doc_idx]
            self._doc_term_freq[collection][doc_idx] = Counter()

            for term in tf_counter:
                term_postings = postings.get(term)
                if term_postings is not None:
                    term_postings.pop(doc_idx, None)
                    if not term_postings:
                        postings.pop(term, None)
                new_df = term_doc_freq.get(term, 0) - 1
                if new_df <= 0:
                    term_doc_freq.pop(term, None)
                else:
                    term_doc_freq[term] = new_df

        removed = len(active_targets)
        self._tombstones[collection] += removed
        self._total_docs[collection] -= removed
        self._avg_dl[collection] = self._total_terms[collection] / max(
            self._total_docs[collection], 1
        )

        if self._total_docs[collection] == 0 or (self._tombstones[collection] > len(docs) // 2):
            self._compact_collection(collection)

        return removed

    def upsert_documents(self, documents, collection="default", ids=None, metadatas=None) -> None:
        if not documents:
            return
        if ids is None:
            ids = [f"bm25_{collection}_{i}" for i in range(len(documents))]
        self.remove_documents(collection, ids)
        self.add_documents(documents, collection=collection, ids=ids, metadatas=metadatas)

    # ---- BM25 计算 ----

    def _compact_collection(self, collection: str) -> None:
        docs = self._docs[collection]
        old_term_counts = self._doc_term_count[collection]
        old_term_freqs = self._doc_term_freq[collection]

        new_docs: list[tuple[str, str, dict]] = []
        new_term_counts: list[int] = []
        new_term_freqs: list[Counter] = []
        new_postings: dict[str, dict[int, int]] = {}
        new_df: Counter = Counter()
        new_id_to_idx: dict[str, list[int]] = {}
        new_total_terms = 0

        for old_idx, slot in enumerate(docs):
            if slot is None:
                continue
            new_idx = len(new_docs)
            new_docs.append(slot)
            term_count = old_term_counts[old_idx]
            tf_counter = old_term_freqs[old_idx]
            new_term_counts.append(term_count)
            new_term_freqs.append(tf_counter)
            new_total_terms += term_count
            new_id_to_idx.setdefault(slot[0], []).append(new_idx)
            for term, tf in tf_counter.items():
                new_postings.setdefault(term, {})[new_idx] = tf
                new_df[term] += 1

        self._docs[collection] = new_docs
        self._doc_term_count[collection] = new_term_counts
        self._doc_term_freq[collection] = new_term_freqs
        self._postings[collection] = new_postings
        self._term_doc_freq[collection] = new_df
        self._doc_id_to_idx[collection] = new_id_to_idx
        self._total_terms[collection] = new_total_terms
        self._total_docs[collection] = len(new_docs)
        self._tombstones[collection] = 0
        self._avg_dl[collection] = new_total_terms / max(len(new_docs), 1)

    def _search_collection(
        self,
        query_tokens: list[str],
        collection: str,
        top_k: int,
        metadata_filter: Callable[[dict[str, Any]], bool] | None = None,
    ) -> list[dict[str, Any]]:
        """在单个 collection 内执行 BM25 检索

        ``metadata_filter`` is applied to the scored candidates *before* the
        ``top_k`` truncation so a filtered-out high scorer cannot evict a valid
        lower-ranked document.
        """
        n_docs = self._total_docs.get(collection, 0)
        if n_docs == 0 or top_k <= 0:
            return []
        avg_dl = self._avg_dl.get(collection, 1.0)
        df = self._term_doc_freq.get(collection, Counter())
        postings = self._postings.get(collection, {})
        docs = self._docs.get(collection, [])
        doc_term_counts = self._doc_term_count.get(collection, [])

        query_term_counts = Counter(query_tokens)

        # 预计算 query 中每个 term 的 IDF
        idf_cache = {}
        for term in query_term_counts:
            doc_freq = df.get(term, 0)
            # BM25 IDF 公式（平滑版）
            idf_cache[term] = math.log((n_docs - doc_freq + 0.5) / (doc_freq + 0.5) + 1)

        avg_dl_denom = max(avg_dl, 1)
        scores: dict[int, float] = {}
        for term, query_tf in query_term_counts.items():
            term_postings = postings.get(term)
            if not term_postings:
                continue
            idf = idf_cache[term]
            for doc_idx, tf in term_postings.items():
                if docs[doc_idx] is None:
                    continue
                dl = doc_term_counts[doc_idx]
                # BM25 TF 归一化
                tf_norm = (tf * (self.K1 + 1)) / (
                    tf + self.K1 * (1 - self.B + self.B * dl / avg_dl_denom)
                )
                scores[doc_idx] = scores.get(doc_idx, 0.0) + query_tf * idf * tf_norm

        candidates: list[tuple[float, int]] = [
            (score, doc_idx) for doc_idx, score in scores.items() if score > 0
        ]

        # Filter-before-truncation: a filtered-out high scorer must not consume
        # a top_k slot that belongs to a valid lower-ranked candidate.
        if metadata_filter is not None:
            filtered: list[tuple[float, int]] = []
            for score, doc_idx in candidates:
                slot = docs[doc_idx]
                meta = slot[2] if slot is not None else None
                if metadata_filter(meta or {}):
                    filtered.append((score, doc_idx))
            candidates = filtered

        selected = heapq.nlargest(
            top_k,
            candidates,
            key=lambda item: (item[0], -item[1]),
        )

        results = []
        for score, idx in selected:
            slot = docs[idx]
            if slot is None:
                continue
            doc_id, content, meta = slot
            results.append(
                {
                    "id": doc_id,
                    "content": content,
                    "metadata": meta,
                    "bm25_score": round(score, 4),
                }
            )
        return results

    # ---- 分词 ----

    @staticmethod
    def _tokenize(text: str) -> list[str]:
        """中文分词：优先 jieba，回退到按字切分"""
        text = text.lower().strip()
        if not text:
            return []

        try:
            import jieba

            tokens = list(jieba.cut(text))
            return [t for t in tokens if t.strip()]
        except ImportError:
            # 中文单字 + 英文单词/数字
            tokens = re.findall(r"[a-z0-9]+", text)
            tokens.extend(re.findall(r"[一-鿿]", text))
            return tokens
