"""
rag_engine.graph.edges
~~~~~~~~~~~~~~~~~~~~~~

LangGraph 工作流的条件边函数。

每个条件边函数接收当前状态，返回下一个节点的名称字符串，
用于实现有条件的路由逻辑。
"""

from __future__ import annotations

import logging

from rag_engine.graph.state import RAGGraphState

logger: logging.Logger = logging.getLogger(__name__)


def route_by_query_type(state: RAGGraphState) -> str:
    """根据查询类型路由到不同流程。

    Returns:
        "retrieve"  — factual 类问题，走 RAG 检索流程
        "chitchat"  — 闲聊类问题，直接生成回复
    """
    query_type = state.get("query_type", "factual")

    if query_type == "chitchat":
        logger.info("条件边 [route_by_query_type]: → chitchat")
        return "chitchat"

    logger.info("条件边 [route_by_query_type]: → retrieve")
    return "retrieve"


def check_rerank_quality(state: RAGGraphState) -> str:
    """检查重排序后的文档质量是否足够。

    如果重排序后没有文档，且重试次数未超限，
    则路由到查询改写节点重试；否则直接进入生成。

    Returns:
        "generate"      — 有可用文档，继续生成
        "rewrite_query" — 无可用文档，重试检索
    """
    reranked_documents = state.get("reranked_documents", [])
    retry_count = state.get("retry_count", 0)
    max_retries = 2  # 最多重试 2 次

    if len(reranked_documents) > 0:
        logger.info(
            "条件边 [check_rerank_quality]: %d 篇文档可用 → generate",
            len(reranked_documents),
        )
        return "generate"

    if retry_count >= max_retries:
        logger.warning(
            "条件边 [check_rerank_quality]: 无文档，已达重试上限 (%d) → generate (降级)",
            max_retries,
        )
        return "generate"

    logger.info(
        "条件边 [check_rerank_quality]: 无文档，retry=%d → rewrite_query",
        retry_count,
    )
    return "rewrite_query"
