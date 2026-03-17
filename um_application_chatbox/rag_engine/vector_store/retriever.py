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

import logging
from typing import Any

import weaviate
from langchain_core.documents import Document
from langchain_openai import OpenAIEmbeddings
from langchain_weaviate import WeaviateVectorStore

from rag_engine.config import RAGConfig, get_config

logger: logging.Logger = logging.getLogger(__name__)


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

        self._embeddings: OpenAIEmbeddings = OpenAIEmbeddings(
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
    def retrieve(self, query: str, top_k: int | None = None) -> list[Document]:
        """根据查询文本，从 Weaviate 中检索最相似的文档。

        Args:
            query: 用户的查询文本。
            top_k: 返回的最大文档数量；为 None 时使用配置中的默认值。

        Returns:
            按相似度降序排列的 Document 列表。
        """
        k: int = top_k if top_k is not None else self._config.retrieval_top_k
        results: list[Document] = self._vector_store.similarity_search(
            query=query,
            k=k,
        )
        return results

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
