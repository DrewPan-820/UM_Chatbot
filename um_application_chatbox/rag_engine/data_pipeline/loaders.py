"""
rag_engine.data_pipeline.loaders
~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~

文档加载器：负责从不同来源（PDF、网页等）加载原始文档。
统一返回 LangChain ``Document`` 对象列表。
"""

from __future__ import annotations

from pathlib import Path
from typing import TYPE_CHECKING

from langchain_community.document_loaders import PyPDFLoader, WebBaseLoader
from langchain_core.documents import Document

if TYPE_CHECKING:
    pass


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


def load_web_page(url: str) -> list[Document]:
    """加载单个网页内容并返回 Document 列表。

    Args:
        url: 目标网页的 URL 地址。

    Returns:
        从网页中提取的文本内容 Document 列表。
    """
    loader = WebBaseLoader(url)
    documents: list[Document] = loader.load()
    return documents


def load_pdfs_from_directory(directory: str | Path) -> list[Document]:
    """批量加载目录下所有 PDF 文件。

    Args:
        directory: 包含 PDF 文件的目录路径。

    Returns:
        目录内所有 PDF 文件解析出的 Document 列表。

    Raises:
        FileNotFoundError: 目录路径不存在时抛出。
    """
    dir_path = Path(directory)
    if not dir_path.is_dir():
        raise FileNotFoundError(f"目录不存在: {dir_path}")

    all_documents: list[Document] = []
    for pdf_file in sorted(dir_path.glob("*.pdf")):
        all_documents.extend(load_pdf(pdf_file))

    return all_documents
