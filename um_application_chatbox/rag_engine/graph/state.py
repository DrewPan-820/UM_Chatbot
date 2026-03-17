"""
rag_engine.graph.state
~~~~~~~~~~~~~~~~~~~~~~

LangGraph 工作流的全局状态定义。

使用 TypedDict 定义流转于各节点之间的数据结构，
每个节点读取所需字段、写入产出字段，实现松耦合。
"""

from __future__ import annotations

from typing import TypedDict

from langchain_core.documents import Document


class RAGGraphState(TypedDict):
    """V2 Advanced RAG 工作流的状态。

    所有节点共享此状态，各自读取/写入所需字段。
    """

    # ---- 输入 ----
    question: str
    """用户的原始问题。"""

    chat_history: list[dict[str, str]]
    """对话历史 [{"role": "user"|"assistant", "content": "..."}]。"""

    user_profile: dict[str, object]
    """当前登录用户画像（可选），用于个性化回答。"""

    # ---- 查询分析 ----
    query_type: str
    """问题类型: "factual" | "chitchat"。"""

    rewritten_query: str
    """改写后的查询（用于重试检索时使用）。"""

    # ---- 检索 ----
    documents: list[Document]
    """检索到的原始文档列表。"""

    # ---- 评分 & 重排 ----
    graded_documents: list[Document]
    """经过相关性评分过滤后的文档。"""

    reranked_documents: list[Document]
    """重排序后的最终文档（作为生成器的上下文）。"""

    # ---- 生成 ----
    answer: str
    """最终生成的回答文本。"""

    reasoning: str
    """CoT 推理过程（供调试/展示用）。"""

    confidence: float
    """回答的置信度 0.0-1.0。"""

    sources: list[dict]
    """引用的来源文档信息。"""

    # ---- 控制流 ----
    retry_count: int
    """当前重试次数（用于防止无限循环）。"""
