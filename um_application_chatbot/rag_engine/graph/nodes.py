"""
rag_engine.graph.nodes
~~~~~~~~~~~~~~~~~~~~~~

LangGraph 工作流的节点函数。

每个节点是一个纯函数：接收 RAGGraphState → 返回更新后的部分状态。
节点内部调用 components/ 层的组件完成实际工作。

优化后的节点清单（去掉了独立的 grade_documents，合并进 rerank）：
    - analyze_query     : 查询分类（factual / chitchat）
    - retrieve          : 从 Weaviate 向量库检索文档
    - rerank            : 并发 LLM 评分 + 过滤 + 重排序（合并了 grading）
    - generate          : 结构化生成回答（CoT）
    - rewrite_query     : 查询改写（检索质量不够时重试）
    - chitchat_response : 处理闲聊类问题
"""

from __future__ import annotations

import logging
from typing import Any

from rag_engine.components.generator import StructuredGenerator
from rag_engine.components.query_analyzer import QueryAnalyzer
from rag_engine.components.reranker import LLMReranker
from rag_engine.config import RAGConfig
from rag_engine.graph.state import RAGGraphState
from rag_engine.vector_store.retriever import VectorRetriever

logger: logging.Logger = logging.getLogger(__name__)


# ===================================================================
# 节点工厂：将 components 注入到节点闭包中
# ===================================================================

class RAGNodes:
    """管理所有图节点的工厂类。

    初始化时创建所有组件实例，然后通过方法暴露各个节点函数。
    这样 LangGraph 的 add_node() 就可以直接传入 self.xxx 方法。
    """

    def __init__(self, config: RAGConfig) -> None:
        self._config = config
        self._query_analyzer = QueryAnalyzer(config=config)
        self._retriever = VectorRetriever(config=config)
        self._reranker = LLMReranker(config=config)
        self._generator = StructuredGenerator(config=config)

    # ------------------------------------------------------------------
    # 节点 1：查询分析
    # ------------------------------------------------------------------
    def analyze_query(self, state: RAGGraphState) -> dict[str, Any]:
        """分析用户查询，确定类型。"""
        question = state["question"]
        classification = self._query_analyzer.classify(question)

        logger.info("节点 [analyze_query]: type=%s", classification.query_type)
        return {
            "query_type": classification.query_type,
            "rewritten_query": question,  # 初始使用原始查询
        }

    # ------------------------------------------------------------------
    # 节点 2：检索
    # ------------------------------------------------------------------
    def retrieve(self, state: RAGGraphState) -> dict[str, Any]:
        """从向量库检索文档。"""
        query = state.get("rewritten_query") or state["question"]
        # 重排序启用时，检索更多文档供筛选
        sample_size = (
            self._config.reranker_sample_size
            if self._config.reranker_enabled
            else self._config.retrieval_top_k
        )
        documents = self._retriever.retrieve(query=query, top_k=sample_size)

        logger.info("节点 [retrieve]: 检索到 %d 篇文档", len(documents))
        return {"documents": documents}

    # ------------------------------------------------------------------
    # 节点 3：并发重排序（合并了 grading + reranking）
    # ------------------------------------------------------------------
    def rerank(self, state: RAGGraphState) -> dict[str, Any]:
        """对检索文档做并发 LLM 评分 + 过滤 + 重排序。

        优化点：
        - 合并了原来的 grade_documents + rerank 两个节点
        - 使用 ThreadPoolExecutor 并发评分
        - 10 篇文档从串行 ~80 秒 → 并发 ~8 秒
        """
        question = state["question"]
        documents = state.get("documents", [])

        if self._config.reranker_enabled and documents:
            reranked = self._reranker.rerank(query=question, documents=documents)
        else:
            reranked = documents

        logger.info("节点 [rerank]: %d → %d 文档", len(documents), len(reranked))
        return {"reranked_documents": reranked}

    # ------------------------------------------------------------------
    # 节点 4：结构化生成
    # ------------------------------------------------------------------
    def generate(self, state: RAGGraphState) -> dict[str, Any]:
        """使用 CoT 结构化生成回答。"""
        question = state["question"]
        documents = state.get("reranked_documents", [])
        chat_history = state.get("chat_history", [])
        user_profile = state.get("user_profile", {})

        result = self._generator.generate(
            question=question,
            documents=documents,
            chat_history=chat_history,
            user_profile=user_profile,
        )

        # 清洗 metadata：确保所有值都是 JSON 可序列化的基本类型
        sources = []
        for doc in documents:
            clean_meta = {}
            for k, v in (doc.metadata or {}).items():
                clean_meta[str(k)] = str(v) if not isinstance(v, (str, int, float, bool, type(None))) else v
            sources.append({"content": doc.page_content, "metadata": clean_meta})

        logger.info("节点 [generate]: confidence=%.2f", result.confidence)
        return {
            "answer": result.answer,
            "reasoning": result.step_by_step_analysis,
            "confidence": result.confidence,
            "sources": sources,
        }

    # ------------------------------------------------------------------
    # 节点 5：查询改写（重试时使用）
    # ------------------------------------------------------------------
    def rewrite_query(self, state: RAGGraphState) -> dict[str, Any]:
        """改写查询以提高检索效果。"""
        question = state["question"]
        retry_count = state.get("retry_count", 0)

        rewritten = self._query_analyzer.rewrite(question)

        logger.info("节点 [rewrite_query]: retry=%d, '%s'", retry_count + 1, rewritten.rewritten_query[:50])
        return {
            "rewritten_query": rewritten.rewritten_query,
            "retry_count": retry_count + 1,
        }

    # ------------------------------------------------------------------
    # 节点 6：闲聊回复
    # ------------------------------------------------------------------
    def chitchat_response(self, state: RAGGraphState) -> dict[str, Any]:
        """处理闲聊类问题。"""
        question = state["question"]
        chat_history = state.get("chat_history", [])

        answer = self._generator.chitchat(question=question, chat_history=chat_history)

        logger.info("节点 [chitchat]: 闲聊回复生成完毕")
        return {
            "answer": answer,
            "reasoning": "",
            "confidence": 1.0,
            "sources": [],
        }

    # ------------------------------------------------------------------
    # 资源清理
    # ------------------------------------------------------------------
    def close(self) -> None:
        """释放底层资源。"""
        self._retriever.close()
        logger.info("RAGNodes 资源已释放")
