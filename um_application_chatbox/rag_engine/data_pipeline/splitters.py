"""
rag_engine.data_pipeline.splitters
~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~

文本分块器：将加载器返回的长文档切分为更小的文本块，
以便向量化存储和精准检索。
"""

from __future__ import annotations

from langchain_core.documents import Document
from langchain_text_splitters import RecursiveCharacterTextSplitter

from rag_engine.config import RAGConfig, get_config


def split_documents(
    documents: list[Document],
    config: RAGConfig | None = None,
) -> list[Document]:
    """将 Document 列表按配置参数进行递归字符切分。

    Args:
        documents: 待切分的原始文档列表。
        config:    RAG 配置实例；若为 None 则使用默认配置。

    Returns:
        切分后的 Document 列表（每个 chunk 保留原始 metadata）。
    """
    if config is None:
        config = get_config()

    splitter = RecursiveCharacterTextSplitter(
        chunk_size=config.chunk_size,
        chunk_overlap=config.chunk_overlap,
        length_function=len,
        is_separator_regex=False,
    )

    chunks: list[Document] = splitter.split_documents(documents)
    return chunks
