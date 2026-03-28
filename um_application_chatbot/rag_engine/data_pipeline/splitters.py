"""
rag_engine.data_pipeline.splitters
~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~

文本分块器：将加载器返回的长文档切分为更小的文本块，
以便向量化存储和精准检索。

支持两种模式：
- 传统单层分块（split_documents）
- Parent-Child 二级分块（split_documents_with_parents）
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


def split_documents_with_parents(
    documents: list[Document],
    doc_id: str,
    config: RAGConfig | None = None,
) -> tuple[list[Document], list[Document]]:
    """Parent-Child 二级分块。

    第一层切大块（parent），第二层在每个 parent 内切小块（child）。
    child 用于向量化检索，parent 存原文到 MySQL 供回溯。

    Args:
        documents: 原始文档列表（通常是 PDF 加载出的按页 Document）。
        doc_id:    文档 ID，用于生成 parent_id。
        config:    RAG 配置；为 None 则使用默认配置。

    Returns:
        (children, parents) 元组：
        - children: 小块列表，metadata 中含 ``parent_id``
        - parents:  大块列表，metadata 中含 ``parent_id`` 和 ``chunk_index``
    """
    if config is None:
        config = get_config()

    parent_splitter = RecursiveCharacterTextSplitter(
        chunk_size=config.parent_chunk_size,
        chunk_overlap=config.parent_chunk_overlap,
        length_function=len,
        is_separator_regex=False,
    )
    child_splitter = RecursiveCharacterTextSplitter(
        chunk_size=config.chunk_size,
        chunk_overlap=config.chunk_overlap,
        length_function=len,
        is_separator_regex=False,
    )

    parents_raw: list[Document] = parent_splitter.split_documents(documents)

    parents: list[Document] = []
    children: list[Document] = []

    for idx, parent in enumerate(parents_raw):
        parent_id = f"{doc_id}_p{idx}"

        parent_meta = dict(parent.metadata or {})
        parent_meta["parent_id"] = parent_id
        parent_meta["chunk_index"] = idx
        parent_meta["doc_id"] = doc_id
        parent.metadata = parent_meta
        parents.append(parent)

        sub_chunks = child_splitter.split_documents([parent])
        for child_idx, child in enumerate(sub_chunks):
            child_meta = dict(child.metadata or {})
            child_meta["parent_id"] = parent_id
            child_meta["child_index"] = child_idx
            child_meta["doc_id"] = doc_id
            child.metadata = child_meta
            children.append(child)

    return children, parents
