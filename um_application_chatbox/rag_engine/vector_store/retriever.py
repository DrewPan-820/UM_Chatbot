"""
rag_engine.vector_store.retriever
~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~

Weaviate 向量数据库的封装层。
提供文档入库（ingest）和相似度检索（retrieve）两大核心能力。

.. note::
    类名保留 ``VectorRetriever`` 而非绑定具体数据库名，
    上层 ``nodes.py`` 通过统一接口 ``ingest / retrieve`` 调用，
    未来替换向量库只需改此文件。
"""

from __future__ import annotations

import hashlib
import logging
import time
from typing import Any

import httpx
import weaviate
from langchain_core.documents import Document
from langchain_core.embeddings import Embeddings
from langchain_openai import OpenAIEmbeddings
from langchain_weaviate import WeaviateVectorStore
from weaviate.classes.query import Filter

from rag_engine.config import RAGConfig, get_config

logger: logging.Logger = logging.getLogger(__name__)


class HTTPEmbeddingClient:
    """本地 HTTP embedding 服务客户端（OpenAI-compatible 优先）。"""

    def __init__(self, config: RAGConfig) -> None:
        self._base = config.embedding_api_base.rstrip("/")
        self._path = config.embedding_api_path if config.embedding_api_path.startswith("/") else f"/{config.embedding_api_path}"
        self._model = config.embedding_api_model
        self._api_key = config.embedding_api_key
        self._timeout = max(1.0, float(config.embedding_api_timeout_seconds))

    @property
    def configured(self) -> bool:
        return bool(self._base and self._model)

    def embed(self, texts: list[str]) -> list[list[float]]:
        if not texts:
            return []
        if not self.configured:
            raise RuntimeError("embedding HTTP 服务未配置。")

        url = f"{self._base}{self._path}"
        headers: dict[str, str] = {"Content-Type": "application/json"}
        if self._api_key:
            headers["Authorization"] = f"Bearer {self._api_key}"

        payload = {
            "model": self._model,
            "input": texts,
        }
        with httpx.Client(timeout=self._timeout) as client:
            response = client.post(url, json=payload, headers=headers)
            response.raise_for_status()
            data = response.json()

        if isinstance(data, dict) and isinstance(data.get("data"), list):
            items = sorted(
                data["data"],
                key=lambda x: int(x.get("index", 0)) if isinstance(x, dict) else 0,
            )
            vectors = [item.get("embedding") for item in items if isinstance(item, dict)]
        elif isinstance(data, dict) and isinstance(data.get("embeddings"), list):
            vectors = data["embeddings"]
        else:
            raise RuntimeError("embedding 响应格式不支持。")

        if len(vectors) != len(texts):
            raise RuntimeError(
                f"embedding 数量不匹配，expect={len(texts)}, got={len(vectors)}",
            )
        return [list(map(float, vec)) for vec in vectors]


class HTTPEmbeddingsAdapter(Embeddings):
    """LangChain Embeddings 适配器。"""

    def __init__(self, client: HTTPEmbeddingClient) -> None:
        self._client = client

    def embed_documents(self, texts: list[str]) -> list[list[float]]:
        return self._client.embed(texts)

    def embed_query(self, text: str) -> list[float]:
        vectors = self._client.embed([text])
        return vectors[0]


class HTTPRerankerClient:
    """本地 HTTP reranker 服务客户端。"""

    def __init__(self, config: RAGConfig) -> None:
        self._enabled = config.reranker_enabled
        self._base = config.reranker_api_base.rstrip("/")
        self._path = config.reranker_api_path if config.reranker_api_path.startswith("/") else f"/{config.reranker_api_path}"
        self._model = config.reranker_api_model
        self._api_key = config.reranker_api_key
        self._timeout = max(1.0, float(config.reranker_api_timeout_seconds))

    @property
    def configured(self) -> bool:
        return self._enabled and bool(self._base and self._model)

    def rerank(
        self,
        query: str,
        documents: list[Document],
        top_k: int,
    ) -> list[Document]:
        if not self.configured or not documents:
            return documents[:top_k]

        url = f"{self._base}{self._path}"
        headers: dict[str, str] = {"Content-Type": "application/json"}
        if self._api_key:
            headers["Authorization"] = f"Bearer {self._api_key}"

        passages = [doc.page_content for doc in documents]
        payload = {
            "model": self._model,
            "query": query,
            "documents": passages,
            "top_k": top_k,
            "top_n": top_k,
        }

        with httpx.Client(timeout=self._timeout) as client:
            response = client.post(url, json=payload, headers=headers)
            response.raise_for_status()
            data = response.json()

        ranked_indices: list[int] = []
        if isinstance(data, dict) and isinstance(data.get("results"), list):
            ranked_indices = [
                int(item.get("index"))
                for item in data["results"]
                if isinstance(item, dict) and item.get("index") is not None
            ]
        elif isinstance(data, dict) and isinstance(data.get("data"), list):
            ranked_indices = [
                int(item.get("index"))
                for item in data["data"]
                if isinstance(item, dict) and item.get("index") is not None
            ]
        elif isinstance(data, list):
            ranked_indices = [int(i) for i in data]
        else:
            raise RuntimeError("reranker 响应格式不支持。")

        picked: list[Document] = []
        used: set[int] = set()
        for idx in ranked_indices:
            if 0 <= idx < len(documents) and idx not in used:
                used.add(idx)
                picked.append(documents[idx])
            if len(picked) >= top_k:
                break

        if len(picked) < top_k:
            for i, doc in enumerate(documents):
                if i in used:
                    continue
                picked.append(doc)
                if len(picked) >= top_k:
                    break

        return picked[:top_k]


class VectorRetriever:
    """基于 Weaviate 的向量检索器。

    封装了 Weaviate 的连接初始化、文档写入与相似度查询逻辑，
    对外暴露简洁的 ``ingest`` / ``retrieve`` 方法。

    Attributes:
        _config:       RAG 配置实例。
        _embeddings:   OpenAI Embedding 模型实例。
        _client:       Weaviate v4 客户端实例。
        _vector_store: LangChain WeaviateVectorStore 实例。
    """

    def __init__(self, config: RAGConfig | None = None) -> None:
        """初始化 VectorRetriever。

        Args:
            config: RAG 配置实例；若为 None 则使用默认配置。
        """
        self._config: RAGConfig = config or get_config()

        self._embedding_http = HTTPEmbeddingClient(self._config)
        self._reranker_http = HTTPRerankerClient(self._config)
        if self._embedding_http.configured:
            self._embeddings: Embeddings = HTTPEmbeddingsAdapter(self._embedding_http)
            logger.info(
                "VectorRetriever embedding backend: local HTTP (%s)",
                self._config.embedding_api_base,
            )
        else:
            self._embeddings = OpenAIEmbeddings(
                model=self._config.embedding_model_name,
                openai_api_key=self._config.openai_api_key,
                openai_api_base=self._config.openai_base_url,
                # 关闭 tiktoken 分词：Dashscope 等非 OpenAI 原生 API
                # 不支持 token 数组输入，只接受原始文本字符串
                check_embedding_ctx_length=False,
            )

        # Weaviate v4 客户端：连接 Weaviate Cloud
        self._client: weaviate.WeaviateClient = weaviate.connect_to_weaviate_cloud(
            cluster_url=self._config.weaviate_url,
            auth_credentials=weaviate.auth.AuthApiKey(self._config.weaviate_api_key),
        )

        self._vector_store: WeaviateVectorStore = WeaviateVectorStore(
            client=self._client,
            index_name=self._config.weaviate_index_name,
            text_key=self._config.weaviate_text_key,
            embedding=self._embeddings,
        )
        self._collection = self._client.collections.get(self._config.weaviate_index_name)
        self._last_retrieval_stats: dict[str, Any] = {}

        logger.info(
            "VectorRetriever 已连接 Weaviate Cloud @ %s (index=%s)",
            self._config.weaviate_url,
            self._config.weaviate_index_name,
        )

    # ------------------------------------------------------------------
    # 写入
    # ------------------------------------------------------------------
    # Dashscope text-embedding-v3 每次请求最多 10 条文本
    EMBEDDING_BATCH_SIZE: int = 10

    def ingest(self, documents: list[Document]) -> None:
        """将文档列表写入 Weaviate 向量数据库。

        为兼容 Dashscope 等有批次大小限制的 Embedding API，
        自动将文档按 ``EMBEDDING_BATCH_SIZE`` 分批写入。

        Args:
            documents: 待入库的 Document 列表（通常是已分块的文档）。
        """
        if not documents:
            return

        total: int = len(documents)
        for i in range(0, total, self.EMBEDDING_BATCH_SIZE):
            batch: list[Document] = documents[i : i + self.EMBEDDING_BATCH_SIZE]
            self._vector_store.add_documents(batch)
            logger.info(
                "已写入第 %d~%d 块（共 %d 块）",
                i + 1, min(i + self.EMBEDDING_BATCH_SIZE, total), total,
            )

        logger.info("全部 %d 篇文档已写入 Weaviate", total)

    # ------------------------------------------------------------------
    # 检索
    # ------------------------------------------------------------------
    @staticmethod
    def _doc_key(doc: Document) -> str:
        meta = doc.metadata or {}
        if meta.get("weaviate_uuid"):
            return str(meta["weaviate_uuid"])
        raw = f"{meta.get('doc_id','')}|{meta.get('chunk_id','')}|{doc.page_content[:200]}"
        return hashlib.sha256(raw.encode("utf-8")).hexdigest()

    @staticmethod
    def _build_weaviate_filter(
        faculty: str = "",
        programme: str = "",
        scope: str = "",
        doc_type: str = "",
    ) -> Filter | None:
        parts: list[Any] = []
        if faculty:
            parts.append(Filter.by_property("faculty").equal(faculty))
        if programme:
            parts.append(Filter.by_property("programme").equal(programme))
        if scope:
            parts.append(Filter.by_property("scope").equal(scope))
        if doc_type:
            parts.append(Filter.by_property("doc_type").equal(doc_type))
        if not parts:
            return None
        combined = parts[0]
        for p in parts[1:]:
            combined = combined & p
        return combined

    def _vector_retrieve(
        self,
        query: str,
        limit: int,
        *,
        faculty: str = "",
        programme: str = "",
        scope: str = "",
        doc_type: str = "",
    ) -> list[Document]:
        wf = self._build_weaviate_filter(faculty=faculty, programme=programme, scope=scope, doc_type=doc_type)
        if wf is not None:
            return self._vector_store.similarity_search(
                query=query, k=limit, filters=wf,
            )
        return self._vector_store.similarity_search(query=query, k=limit)

    def _bm25_retrieve(self, query: str, limit: int, *, faculty: str = "", programme: str = "", scope: str = "", doc_type: str = "") -> list[Document]:
        try:
            wf = self._build_weaviate_filter(faculty=faculty, programme=programme, scope=scope, doc_type=doc_type)
            bm25_kwargs: dict[str, Any] = {
                "query": query,
                "query_properties": [self._config.weaviate_text_key],
                "limit": limit,
            }
            if wf is not None:
                bm25_kwargs["filters"] = wf
            result = self._collection.query.bm25(**bm25_kwargs)
        except Exception:
            logger.exception("BM25 检索失败，已回退为空结果")
            return []

        docs: list[Document] = []
        for obj in getattr(result, "objects", []):
            props = dict(getattr(obj, "properties", {}) or {})
            content = str(props.pop(self._config.weaviate_text_key, "") or "")
            if not content:
                continue
            props["weaviate_uuid"] = str(getattr(obj, "uuid", ""))
            docs.append(Document(page_content=content, metadata=props))
        return docs

    def _merge_hybrid(
        self,
        vector_docs: list[Document],
        bm25_docs: list[Document],
    ) -> list[Document]:
        alpha = min(max(self._config.hybrid_merge_alpha, 0.0), 1.0)
        scored: dict[str, dict[str, Any]] = {}

        for rank, doc in enumerate(vector_docs):
            key = self._doc_key(doc)
            entry = scored.setdefault(key, {"doc": doc, "score": 0.0})
            entry["score"] += alpha * (1.0 / (rank + 1))
        for rank, doc in enumerate(bm25_docs):
            key = self._doc_key(doc)
            entry = scored.setdefault(key, {"doc": doc, "score": 0.0})
            entry["score"] += (1.0 - alpha) * (1.0 / (rank + 1))

        merged = sorted(scored.values(), key=lambda item: item["score"], reverse=True)
        return [item["doc"] for item in merged]

    def _rerank_with_http(
        self,
        query: str,
        documents: list[Document],
        top_k: int,
    ) -> tuple[list[Document], bool]:
        if not self._reranker_http.configured:
            return documents[:top_k], False
        try:
            reranked = self._reranker_http.rerank(query=query, documents=documents, top_k=top_k)
            return reranked, True
        except Exception:
            logger.exception("本地 reranker 调用失败，降级为原始排序")
            return documents[:top_k], False

    def get_last_retrieval_stats(self) -> dict[str, Any]:
        return dict(self._last_retrieval_stats)

    def retrieve(
        self,
        query: str,
        top_k: int | None = None,
        *,
        faculty: str = "",
        programme: str = "",
        scope: str = "",
        doc_type: str = "",
        expand_to_parent: bool = True,
    ) -> list[Document]:
        """根据查询文本执行可切换检索策略（vector/hybrid）。

        Args:
            query: 查询文本。
            top_k: 返回数量。
            faculty: 按学院过滤（可选）。
            programme: 按专业过滤（可选）。
            scope: 按主题过滤（admission/fees/curriculum/scholarship/campus_life/general）。
            doc_type: 按文档类型过滤（handbook/policy/faq/brochure/form/other）。
            expand_to_parent: 若为 True 且启用了 parent-child，
                              自动将 child → parent 回溯，返回 parent 大块。
        """
        started = time.perf_counter()
        k: int = top_k if top_k is not None else self._config.retrieval_top_k
        mode = (self._config.retrieval_mode or "vector").strip().lower()
        sample_size = max(k, self._config.reranker_sample_size)

        filter_kw = {"faculty": faculty, "programme": programme, "scope": scope, "doc_type": doc_type}
        has_filters = any(filter_kw.values())

        vector_docs: list[Document] = []
        bm25_docs: list[Document] = []
        filter_fallback = False

        def _search(fkw: dict[str, str]) -> tuple[list[Document], list[Document], list[Document]]:
            vd: list[Document] = []
            bd: list[Document] = []
            if mode == "hybrid":
                vector_n = max(sample_size, self._config.hybrid_vector_candidates)
                bm25_n = max(sample_size, self._config.hybrid_bm25_candidates)
                vd = self._vector_retrieve(query=query, limit=vector_n, **fkw)
                bd = self._bm25_retrieve(query=query, limit=bm25_n, **fkw)
                cands = self._merge_hybrid(vector_docs=vd, bm25_docs=bd)
            else:
                vd = self._vector_retrieve(query=query, limit=sample_size, **fkw)
                cands = vd
            return vd, bd, cands

        vector_docs, bm25_docs, candidates = _search(filter_kw)

        if not candidates and has_filters:
            logger.info(
                "过滤检索 0 条命中，回退无过滤搜索 (faculty=%s, programme=%s, scope=%s, doc_type=%s)",
                faculty, programme, scope, doc_type,
            )
            no_filter_kw = {"faculty": "", "programme": "", "scope": "", "doc_type": ""}
            vector_docs, bm25_docs, candidates = _search(no_filter_kw)
            filter_fallback = True

        if mode != "hybrid":
            mode = "vector"

        final_docs, rerank_used = self._rerank_with_http(
            query=query,
            documents=candidates,
            top_k=k,
        )

        parent_expanded = False
        if expand_to_parent and self._config.parent_child_enabled and final_docs:
            expanded = self._expand_to_parents(final_docs)
            if expanded:
                final_docs = expanded
                parent_expanded = True

        elapsed_ms = (time.perf_counter() - started) * 1000.0
        self._last_retrieval_stats = {
            "mode": mode,
            "vector_candidates": len(vector_docs),
            "bm25_candidates": len(bm25_docs),
            "fused_candidates": len(candidates),
            "returned": len(final_docs),
            "rerank_used": rerank_used,
            "parent_expanded": parent_expanded,
            "filter_fallback": filter_fallback,
            "elapsed_ms": round(elapsed_ms, 1),
        }
        return final_docs

    @staticmethod
    def _expand_to_parents(docs: list[Document]) -> list[Document]:
        """将 child documents 回溯为 parent documents（去重、保序）。"""
        from chat_api.models import KnowledgeParentChunk

        parent_ids: list[str] = []
        seen: set[str] = set()
        for doc in docs:
            pid = (doc.metadata or {}).get("parent_id", "")
            if pid and pid not in seen:
                seen.add(pid)
                parent_ids.append(pid)

        if not parent_ids:
            return []

        parent_rows = KnowledgeParentChunk.objects.filter(
            parent_id__in=parent_ids,
        )
        parent_map: dict[str, KnowledgeParentChunk] = {
            row.parent_id: row for row in parent_rows
        }

        expanded: list[Document] = []
        seen_expanded: set[str] = set()
        for doc in docs:
            pid = (doc.metadata or {}).get("parent_id", "")
            if pid and pid in parent_map and pid not in seen_expanded:
                seen_expanded.add(pid)
                row = parent_map[pid]
                meta = dict(doc.metadata or {})
                meta["is_parent"] = True
                meta["parent_id"] = pid
                expanded.append(Document(page_content=row.content, metadata=meta))
            elif not pid:
                expanded.append(doc)

        return expanded

    def delete_by_doc_id(self, doc_id: str, batch_size: int = 200) -> int:
        """按文档 ID 删除知识库向量。"""
        total = 0
        while True:
            result = self._collection.query.fetch_objects(
                filters=Filter.by_property("doc_id").equal(doc_id),
                limit=batch_size,
                return_properties=[],
            )
            objects = getattr(result, "objects", []) or []
            if not objects:
                break
            for obj in objects:
                self._collection.data.delete_by_id(obj.uuid)
                total += 1
            if len(objects) < batch_size:
                break
        return total

    # ------------------------------------------------------------------
    # LangChain 原生接口
    # ------------------------------------------------------------------
    def as_langchain_retriever(self) -> Any:
        """返回 LangChain 原生 Retriever 接口，便于在链（Chain）中直接使用。

        Returns:
            langchain VectorStoreRetriever 实例。
        """
        return self._vector_store.as_retriever(
            search_kwargs={"k": self._config.retrieval_top_k},
        )

    # ------------------------------------------------------------------
    # 资源清理
    # ------------------------------------------------------------------
    def close(self) -> None:
        """关闭 Weaviate 客户端连接，释放资源。"""
        self._client.close()
        logger.info("Weaviate 客户端连接已关闭")
