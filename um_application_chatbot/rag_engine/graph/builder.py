"""
rag_engine.graph.builder
~~~~~~~~~~~~~~~~~~~~~~~~

V2 Advanced RAG 的 LangGraph 图构建器。

将 nodes + edges 组装为一个可编译、可执行的 StateGraph。

优化后的工作流拓扑（合并了 grade + rerank，并发评分）::

    START
      │
      ▼
    analyze_query
      │
      ├─ "factual" ─────────────────┐
      │                              ▼
      │                           retrieve
      │                              │
      │                              ▼
      │                       rerank (并发评分+过滤+排序)
      │                              │
      │                  ┌───────────┤
      │            有相关文档    无相关文档 & retry<2
      │                  │           │
      │                  ▼           ▼
      │              generate   rewrite_query
      │                  │           │
      │                  ▼           └──→ retrieve (循环)
      │                 END
      │
      └─ "chitchat" ──────────────┐
                                   ▼
                             chitchat_response
                                   │
                                   ▼
                                  END

LLM 调用次数（优化前 vs 优化后）:
    优化前: 1(分类) + 10(评分串行) + 10(重排串行) + 1(生成) = 22 次串行 ~3min
    优化后: 1(分类) + 10(评分并发) + 1(生成) = 12 次但并发 ~20s
"""

from __future__ import annotations

import logging

from langgraph.graph import END, START, StateGraph

from rag_engine.config import RAGConfig, get_config
from rag_engine.graph.edges import check_rerank_quality, route_by_query_type
from rag_engine.graph.nodes import RAGNodes
from rag_engine.graph.state import RAGGraphState

logger: logging.Logger = logging.getLogger(__name__)


def build_rag_graph(config: RAGConfig | None = None) -> tuple:
    """构建并编译 V2 Advanced RAG 工作流图。

    Args:
        config: RAG 配置；为 None 时从环境变量加载。

    Returns:
        (compiled_graph, nodes):
            compiled_graph: 编译后的 LangGraph 可执行图。
            nodes:          RAGNodes 实例（持有底层资源，需要 close）。
    """
    if config is None:
        config = get_config()

    # 创建节点管理器（内部初始化所有 components）
    nodes = RAGNodes(config=config)

    # 构建状态图
    graph = StateGraph(RAGGraphState)

    # ------ 添加节点 ------
    graph.add_node("analyze_query", nodes.analyze_query)
    graph.add_node("retrieve", nodes.retrieve)
    graph.add_node("rerank", nodes.rerank)  # 合并了 grade + rerank
    graph.add_node("generate", nodes.generate)
    graph.add_node("rewrite_query", nodes.rewrite_query)
    graph.add_node("chitchat", nodes.chitchat_response)

    # ------ 添加边 ------

    # START → analyze_query
    graph.add_edge(START, "analyze_query")

    # analyze_query → 条件路由
    graph.add_conditional_edges(
        "analyze_query",
        route_by_query_type,
        {
            "retrieve": "retrieve",
            "chitchat": "chitchat",
        },
    )

    # retrieve → rerank（直接进入并发评分+排序）
    graph.add_edge("retrieve", "rerank")

    # rerank → 条件路由（检查重排后文档质量）
    graph.add_conditional_edges(
        "rerank",
        check_rerank_quality,
        {
            "generate": "generate",
            "rewrite_query": "rewrite_query",
        },
    )

    # rewrite_query → retrieve（循环重试）
    graph.add_edge("rewrite_query", "retrieve")

    # 终止边
    graph.add_edge("generate", END)
    graph.add_edge("chitchat", END)

    # 编译
    compiled = graph.compile()
    logger.info("V2 Advanced RAG 图构建完成 (优化版: 并发rerank, 无独立grade)")

    return compiled, nodes
