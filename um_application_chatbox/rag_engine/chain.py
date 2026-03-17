"""
rag_engine.chain
~~~~~~~~~~~~~~~~

V2 Advanced RAG 引擎统一入口。

基于 LangGraph 的有向图工作流：
    analyze_query → retrieve → rerank → generate
支持查询路由、文档评分、LLM 重排序、CoT 推理、失败重试。

提供两种调用方式：
    - invoke() : 同步执行，返回完整 ChatResult
    - stream() : 流式执行，逐步 yield SSE 事件元组
"""

from __future__ import annotations

import logging
from dataclasses import dataclass, field
from typing import Any, Generator

from langchain_core.documents import Document

from rag_engine.config import RAGConfig, get_config

logger: logging.Logger = logging.getLogger(__name__)


# ===========================================================================
# 数据类：执行结果
# ===========================================================================

@dataclass
class ChatResult:
    """RAG 单次执行的结果。

    Attributes:
        answer:           模型生成的回答文本。
        source_documents: 检索命中的原始文档列表（供前端展示引用来源）。
        reasoning:        CoT 推理过程。
        confidence:       回答置信度 0.0-1.0。
    """

    answer: str
    source_documents: list[Document] = field(default_factory=list)
    reasoning: str = ""
    confidence: float = 0.0


# ===========================================================================
# 阶段提示消息（供流式 SSE 使用）
# ===========================================================================

_STAGE_MESSAGES: dict[str, str] = {
    "analyze_query": "🔍 正在分析问题类型…",
    "retrieve": "📚 正在检索相关文档…",
    "rerank": "📊 正在评估文档质量…",
    "generate": "✨ 正在生成回答…",
    "rewrite_query": "🔄 正在优化搜索策略…",
    "chitchat": "💬 正在生成回复…",
}


# ===========================================================================
# 核心：RAGGraphRunner（V2 唯一执行器）
# ===========================================================================

class RAGGraphRunner:
    """V2 Advanced RAG 执行器。

    封装 LangGraph 工作流，提供同步 invoke() 与流式 stream() 两种接口。

    Attributes:
        _compiled_graph: LangGraph 编译后的可执行图。
        _nodes:          RAGNodes 实例（持有底层资源）。
    """

    def __init__(self, config: RAGConfig | None = None) -> None:
        from rag_engine.graph.builder import build_rag_graph

        self._config: RAGConfig = config or get_config()
        self._compiled_graph, self._nodes = build_rag_graph(config=self._config)
        logger.info(
            "RAGGraphRunner 初始化完成 (model=%s)",
            self._config.llm_model_name,
        )

    # ------------------------------------------------------------------
    # 同步执行
    # ------------------------------------------------------------------
    def invoke(
        self,
        question: str,
        chat_history: list[dict[str, str]] | None = None,
        user_profile: dict[str, Any] | None = None,
    ) -> ChatResult:
        """同步执行完整 RAG 工作流，返回最终结果。"""
        initial_state = {
            "question": question,
            "chat_history": chat_history or [],
            "user_profile": user_profile or {},
            "retry_count": 0,
        }

        final_state = self._compiled_graph.invoke(initial_state)

        answer = final_state.get("answer", "")
        reasoning = final_state.get("reasoning", "")
        confidence = final_state.get("confidence", 0.0)
        sources = final_state.get("sources", [])

        source_docs = [
            Document(
                page_content=src.get("content", ""),
                metadata=src.get("metadata", {}),
            )
            for src in sources
        ]

        logger.info(
            "RAG 执行完毕: confidence=%.2f, sources=%d",
            confidence,
            len(source_docs),
        )
        return ChatResult(
            answer=answer,
            source_documents=source_docs,
            reasoning=reasoning,
            confidence=confidence,
        )

    # ------------------------------------------------------------------
    # 流式执行（SSE 事件生成器）
    # ------------------------------------------------------------------
    def stream(
        self,
        question: str,
        chat_history: list[dict[str, str]] | None = None,
        user_profile: dict[str, Any] | None = None,
    ) -> Generator[tuple[str, dict[str, Any]], None, None]:
        """流式执行 RAG 工作流，逐步 yield SSE 事件。

        每个 yield 值为 ``(event_type, data_dict)`` 元组，
        由上层 View 转换为 SSE 文本格式。

        Events:
            ("status",    {"stage": str, "message": str})
            ("reasoning", {"content": str})
            ("answer",    {"content": str})
            ("meta",      {"confidence": float, "sources": list})
            ("done",      {})
        """
        initial_state = {
            "question": question,
            "chat_history": chat_history or [],
            "user_profile": user_profile or {},
            "retry_count": 0,
        }

        for event in self._compiled_graph.stream(initial_state):
            for node_name, state_update in event.items():
                # ---- 阶段状态 ----
                yield (
                    "status",
                    {
                        "stage": node_name,
                        "message": _STAGE_MESSAGES.get(node_name, "处理中…"),
                    },
                )

                # ---- 推理过程（来自 generate 节点） ----
                if state_update.get("reasoning"):
                    yield ("reasoning", {"content": state_update["reasoning"]})

                # ---- 回答文本（来自 generate / chitchat 节点） ----
                if state_update.get("answer"):
                    yield ("answer", {"content": state_update["answer"]})

                # ---- 元信息（置信度 + 来源） ----
                if "sources" in state_update:
                    yield (
                        "meta",
                        {
                            "confidence": state_update.get("confidence", 0.0),
                            "sources": state_update.get("sources", []),
                        },
                    )

        yield ("done", {})

    # ------------------------------------------------------------------
    # 资源清理
    # ------------------------------------------------------------------
    def close(self) -> None:
        """释放底层资源（Weaviate 连接等）。"""
        self._nodes.close()
        logger.info("RAGGraphRunner 资源已释放")


# ===========================================================================
# 模块级单例（应用生命周期内复用，避免每次请求重建连接）
# ===========================================================================

_instance: RAGGraphRunner | None = None


def get_rag_runner() -> RAGGraphRunner:
    """获取 RAGGraphRunner 单例。

    首次调用时创建实例，后续调用直接返回缓存实例。

    Returns:
        RAGGraphRunner: 可复用的 RAG 执行器实例。
    """
    global _instance  # noqa: PLW0603
    if _instance is None:
        _instance = RAGGraphRunner()
    return _instance
