"""
agent.tools.search
~~~~~~~~~~~~~~~~~~~

知识库检索工具：封装 VectorRetriever，
供 Agent 在需要查询事实信息时调用。
支持按 faculty / programme 过滤，以及 parent-child 上下文扩展。
"""

from __future__ import annotations

import logging
from typing import Any, Optional

from langchain_core.tools import tool

from rag_engine.config import RAGConfig, get_config
from rag_engine.vector_store.retriever import VectorRetriever

logger = logging.getLogger(__name__)

_retriever: VectorRetriever | None = None


def _get_retriever() -> VectorRetriever:
    global _retriever
    if _retriever is None:
        _retriever = VectorRetriever()
    return _retriever


@tool
def search_knowledge_base(
    query: str,
    faculty: Optional[str] = None,
    programme: Optional[str] = None,
    scope: Optional[str] = None,
    doc_type: Optional[str] = None,
) -> list[dict[str, Any]]:
    """从 UM（马来亚大学）留学知识库中检索与 query 相关的文档片段。

    重要：每个用户问题通常只需调用 1-2 次本工具。优先不加 filter 做宽泛检索。
    不要用不同 query 反复搜索同一话题。

    适用场景：
    - 回答关于 UM 大学项目、录取要求、学费、课程设置等事实性问题
    - 查找具体项目的申请截止日期、奖学金信息
    - 对比不同项目的要求

    不适用场景：
    - 闲聊或打招呼
    - 询问用户自身信息（应使用 get_user_profile）

    Args:
        query: 检索查询文本，应包含关键信息词。建议使用简洁的英文关键词组合
        faculty: 按学院过滤；仅当用户明确提到具体学院时才传，否则不要传
        programme: 按专业/项目过滤；仅当用户明确提到具体专业时才传，否则不要传
        scope: 按主题过滤，可选值：admission / fees / curriculum / scholarship /
               campus_life / general；不确定时不要传
        doc_type: 按文档类型过滤，可选值：handbook / policy / faq / brochure /
                  form / other；不确定时不要传

    Returns:
        文档片段列表，每个包含 content（原文）和 metadata（来源信息）
    """
    config: RAGConfig = get_config()
    retriever = _get_retriever()
    documents = retriever.retrieve(
        query=query,
        faculty=faculty or "",
        programme=programme or "",
        scope=scope or "",
        doc_type=doc_type or "",
    )
    stats = retriever.get_last_retrieval_stats()
    logger.info(
        "search tool: query='%s' mode=%s vector=%s bm25=%s fused=%s returned=%s "
        "rerank=%s parent_expanded=%s filter_fallback=%s "
        "faculty_filter=%s programme_filter=%s scope_filter=%s doc_type_filter=%s elapsed_ms=%s",
        query[:60],
        stats.get("mode", config.retrieval_mode),
        stats.get("vector_candidates", 0),
        stats.get("bm25_candidates", 0),
        stats.get("fused_candidates", 0),
        stats.get("returned", len(documents)),
        stats.get("rerank_used", False),
        stats.get("parent_expanded", False),
        stats.get("filter_fallback", False),
        faculty or "-",
        programme or "-",
        scope or "-",
        doc_type or "-",
        stats.get("elapsed_ms", "-"),
    )

    results: list[dict[str, Any]] = []
    for idx, doc in enumerate(documents):
        clean_meta: dict[str, Any] = {}
        for k, v in (doc.metadata or {}).items():
            clean_meta[str(k)] = (
                str(v)
                if not isinstance(v, (str, int, float, bool, type(None)))
                else v
            )
        if idx == 0:
            clean_meta["_retrieval_mode"] = stats.get("mode", config.retrieval_mode)
            clean_meta["_retrieval_elapsed_ms"] = stats.get("elapsed_ms", -1)
            clean_meta["_retrieval_vector_candidates"] = stats.get("vector_candidates", 0)
            clean_meta["_retrieval_bm25_candidates"] = stats.get("bm25_candidates", 0)
            clean_meta["_retrieval_rerank_used"] = stats.get("rerank_used", False)
            clean_meta["_retrieval_parent_expanded"] = stats.get("parent_expanded", False)
            clean_meta["_retrieval_filter_fallback"] = stats.get("filter_fallback", False)
        results.append({"content": doc.page_content, "metadata": clean_meta})

    return results
