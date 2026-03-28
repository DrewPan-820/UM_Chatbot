"""
rag_engine.config
~~~~~~~~~~~~~~~~~

集中管理 RAG 引擎所需的各类配置项：
- 大模型 API Keys
- 向量数据库路径
- 文本分块参数
- LLM / Embedding 模型名称
- Advanced RAG 组件参数

所有配置优先从环境变量读取，提供合理的默认值以便本地开发。

.. note::
    此模块 **不依赖 Django settings**，保证 rag_engine 可独立测试运行。
"""

from __future__ import annotations

import os
from dataclasses import dataclass, field


@dataclass(frozen=True)
class RAGConfig:
    """RAG 引擎的全局配置数据类。

    使用 ``frozen=True`` 保证实例化后不可变，避免运行时被意外修改。
    """

    # --- LLM ---
    openai_api_key: str = field(
        default_factory=lambda: os.getenv("OPENAI_API_KEY", ""),
    )
    openai_base_url: str = field(
        default_factory=lambda: os.getenv("OPENAI_BASE_URL", "https://api.openai.com/v1"),
    )
    llm_model_name: str = field(
        default_factory=lambda: os.getenv("LLM_MODEL_NAME", "gpt-4o-mini"),
    )

    # --- Embedding ---
    embedding_model_name: str = field(
        default_factory=lambda: os.getenv("EMBEDDING_MODEL_NAME", "text-embedding-3-small"),
    )

    # --- Weaviate Cloud ---
    weaviate_url: str = field(
        default_factory=lambda: os.getenv("WEAVIATE_URL", ""),
    )
    weaviate_api_key: str = field(
        default_factory=lambda: os.getenv("WEAVIATE_API_KEY", ""),
    )
    weaviate_index_name: str = field(
        default_factory=lambda: os.getenv("WEAVIATE_INDEX_NAME", "Um_application_docs"),
    )
    weaviate_text_key: str = field(
        default_factory=lambda: os.getenv("WEAVIATE_TEXT_KEY", "text"),
    )

    # --- Splitter (child chunks — 用于检索的小块) ---
    chunk_size: int = field(
        default_factory=lambda: int(os.getenv("CHUNK_SIZE", "500")),
    )
    chunk_overlap: int = field(
        default_factory=lambda: int(os.getenv("CHUNK_OVERLAP", "100")),
    )

    # --- Parent-Child Chunking ---
    parent_child_enabled: bool = field(
        default_factory=lambda: os.getenv("PARENT_CHILD_ENABLED", "True").lower() in ("true", "1"),
    )
    parent_chunk_size: int = field(
        default_factory=lambda: int(os.getenv("PARENT_CHUNK_SIZE", "2000")),
    )
    parent_chunk_overlap: int = field(
        default_factory=lambda: int(os.getenv("PARENT_CHUNK_OVERLAP", "200")),
    )

    # --- Auto-Tagging ---
    tagging_enabled: bool = field(
        default_factory=lambda: os.getenv("TAGGING_ENABLED", "True").lower() in ("true", "1"),
    )
    tagging_batch_size: int = field(
        default_factory=lambda: int(os.getenv("TAGGING_BATCH_SIZE", "5")),
    )

    # --- Retriever ---
    retrieval_top_k: int = field(
        default_factory=lambda: int(os.getenv("RETRIEVAL_TOP_K", "4")),
    )
    retrieval_mode: str = field(
        default_factory=lambda: os.getenv("RETRIEVAL_MODE", "vector").strip().lower(),
    )
    hybrid_bm25_candidates: int = field(
        default_factory=lambda: int(os.getenv("HYBRID_BM25_CANDIDATES", "12")),
    )
    hybrid_vector_candidates: int = field(
        default_factory=lambda: int(os.getenv("HYBRID_VECTOR_CANDIDATES", "12")),
    )
    hybrid_merge_alpha: float = field(
        default_factory=lambda: float(os.getenv("HYBRID_MERGE_ALPHA", "0.5")),
    )

    # --- Local Embedding HTTP Service ---
    embedding_api_base: str = field(
        default_factory=lambda: os.getenv("EMBEDDING_API_BASE", "").strip(),
    )
    embedding_api_key: str = field(
        default_factory=lambda: os.getenv("EMBEDDING_API_KEY", "").strip(),
    )
    embedding_api_model: str = field(
        default_factory=lambda: os.getenv("EMBEDDING_MODEL", "").strip(),
    )
    embedding_api_path: str = field(
        default_factory=lambda: os.getenv("EMBEDDING_API_PATH", "/embeddings").strip() or "/embeddings",
    )
    embedding_api_timeout_seconds: float = field(
        default_factory=lambda: float(os.getenv("EMBEDDING_API_TIMEOUT_SECONDS", "20")),
    )

    # =====================================================================
    # Advanced RAG 组件配置
    # =====================================================================

    # --- Reranker（LLM 重排序） ---
    reranker_enabled: bool = field(
        default_factory=lambda: os.getenv("RERANKER_ENABLED", "True").lower() in ("true", "1"),
    )
    reranker_top_k: int = field(
        default_factory=lambda: int(os.getenv("RERANKER_TOP_K", "3")),
    )
    reranker_sample_size: int = field(
        default_factory=lambda: int(os.getenv("RERANKER_SAMPLE_SIZE", "10")),
    )
    reranker_api_base: str = field(
        default_factory=lambda: os.getenv("RERANKER_API_BASE", "").strip(),
    )
    reranker_api_key: str = field(
        default_factory=lambda: os.getenv("RERANKER_API_KEY", "").strip(),
    )
    reranker_api_model: str = field(
        default_factory=lambda: os.getenv("RERANKER_MODEL", "").strip(),
    )
    reranker_api_path: str = field(
        default_factory=lambda: os.getenv("RERANKER_API_PATH", "/rerank").strip() or "/rerank",
    )
    reranker_api_timeout_seconds: float = field(
        default_factory=lambda: float(os.getenv("RERANKER_API_TIMEOUT_SECONDS", "20")),
    )

    # --- Grader（相关性评分阈值） ---
    grader_relevance_threshold: float = field(
        default_factory=lambda: float(os.getenv("GRADER_RELEVANCE_THRESHOLD", "0.5")),
    )

    # --- Query Analyzer ---
    max_query_rewrite_retries: int = field(
        default_factory=lambda: int(os.getenv("MAX_QUERY_REWRITE_RETRIES", "2")),
    )


def get_config() -> RAGConfig:
    """获取 RAG 引擎配置的工厂函数。

    Returns:
        RAGConfig: 从环境变量中加载的不可变配置实例。
    """
    return RAGConfig()
