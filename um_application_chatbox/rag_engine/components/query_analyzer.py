"""
rag_engine.components.query_analyzer
~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~

查询分析器：负责对用户问题进行分类和改写。

借鉴 RAG-Challenge-2 的 Query Routing 思想：
- 将问题分类为 factual / chitchat，路由到不同处理流程
- 对检索效果不佳时进行查询改写（Query Rewrite）
"""

from __future__ import annotations

import logging
from typing import Literal

from langchain_core.prompts import ChatPromptTemplate
from langchain_openai import ChatOpenAI
from pydantic import BaseModel, Field

from rag_engine.config import RAGConfig

logger: logging.Logger = logging.getLogger(__name__)


# ---------------------------------------------------------------------------
# Pydantic 结构化输出模型
# ---------------------------------------------------------------------------

class QueryClassification(BaseModel):
    """查询分类结果。"""

    query_type: Literal["factual", "chitchat"] = Field(
        description=(
            "问题类型：\n"
            "- factual: 与留学申请相关的事实性问题，需要检索知识库\n"
            "- chitchat: 闲聊/打招呼/与留学申请无关的问题"
        ),
    )
    reasoning: str = Field(
        description="分类理由，简要说明为什么归入该类别",
    )


class RewrittenQuery(BaseModel):
    """改写后的查询。"""

    rewritten_query: str = Field(
        description="改写后更适合向量检索的查询文本，要求语义明确、关键词丰富",
    )
    reasoning: str = Field(
        description="改写理由，说明如何优化了原始查询",
    )


# ---------------------------------------------------------------------------
# 查询分析器
# ---------------------------------------------------------------------------

class QueryAnalyzer:
    """查询分析器：分类 + 改写。

    Attributes:
        _llm:  ChatOpenAI 实例，用于调用 LLM 进行分析。
    """

    # 分类 prompt
    _CLASSIFY_PROMPT = ChatPromptTemplate.from_messages([
        (
            "system",
            "你是一个查询分类器。根据用户的问题判断其类型。\n"
            "如果问题与留学申请、大学课程、学费、入学要求、签证、奖学金等相关，归为 factual。\n"
            "如果是打招呼、闲聊、或完全无关的问题，归为 chitchat。\n"
            "请用 JSON 格式回答。",
        ),
        ("human", "{question}"),
    ])

    # 改写 prompt
    _REWRITE_PROMPT = ChatPromptTemplate.from_messages([
        (
            "system",
            "你是一个查询改写专家。用户的原始问题在向量检索中效果不好，\n"
            "请将其改写为一个更适合语义搜索的版本。\n"
            "要求：\n"
            "1. 保持原始问题的核心意图不变\n"
            "2. 使用更精确的关键词\n"
            "3. 补充可能被省略的上下文（如「马来亚大学」「留学申请」等）\n"
            "4. 改写结果应为一个完整的问句\n"
            "请用 JSON 格式回答。",
        ),
        ("human", "原始问题：{question}"),
    ])

    def __init__(self, config: RAGConfig) -> None:
        self._llm = ChatOpenAI(
            model=config.llm_model_name,
            openai_api_key=config.openai_api_key,
            openai_api_base=config.openai_base_url,
            temperature=0,
        )

    def classify(self, question: str) -> QueryClassification:
        """对用户问题进行分类。

        Args:
            question: 用户原始问题。

        Returns:
            QueryClassification: 包含 query_type 和 reasoning 的分类结果。
        """
        chain = self._CLASSIFY_PROMPT | self._llm.with_structured_output(QueryClassification)
        result: QueryClassification = chain.invoke({"question": question})
        logger.info("查询分类: type=%s, reason=%s", result.query_type, result.reasoning[:60])
        return result

    def rewrite(self, question: str) -> RewrittenQuery:
        """改写查询以提高检索效果。

        Args:
            question: 原始查询文本。

        Returns:
            RewrittenQuery: 改写后的查询及理由。
        """
        chain = self._REWRITE_PROMPT | self._llm.with_structured_output(RewrittenQuery)
        result: RewrittenQuery = chain.invoke({"question": question})
        logger.info("查询改写: '%s' → '%s'", question[:40], result.rewritten_query[:40])
        return result
