"""
rag_engine.data_pipeline.loaders
~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~

文档加载器：负责从 PDF 文件加载原始文档。
统一返回 LangChain ``Document`` 对象列表。
"""

from __future__ import annotations

from pathlib import Path

from langchain_community.document_loaders import PyPDFLoader
from langchain_core.documents import Document


def load_pdf(file_path: str | Path) -> list[Document]:
    """加载单个 PDF 文件并返回 Document 列表。

    Args:
        file_path: PDF 文件的路径。

    Returns:
        从 PDF 中解析出的所有页面，每页对应一个 Document。

    Raises:
        FileNotFoundError: 文件路径不存在时抛出。
    """
    path = Path(file_path)
    if not path.exists():
        raise FileNotFoundError(f"PDF 文件不存在: {path}")

    loader = PyPDFLoader(str(path))
    documents: list[Document] = loader.load()
    return documents
