"""
rag_engine.components.reranker
~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~

LLM 重排序器：对检索结果进行并发评分 + 排序，提升最终上下文质量。

借鉴 RAG-Challenge-2 的 LLM Reranking 策略，但做了关键优化：
- 使用 ThreadPoolExecutor 并发评分（而非串行）
- 同时承担过滤（grading）和排序（ranking）双重职责
- 10 篇文档并发评分 → 原需 ~80 秒，现只需 ~8 秒
"""

from __future__ import annotations

import logging
from concurrent.futures import ThreadPoolExecutor, as_completed

from langchain_core.documents import Document
from langchain_core.prompts import ChatPromptTemplate
from langchain_openai import ChatOpenAI
from pydantic import BaseModel, Field

from rag_engine.config import RAGConfig

logger: logging.Logger = logging.getLogger(__name__)


# ---------------------------------------------------------------------------
# Pydantic 结构化输出模型
# ---------------------------------------------------------------------------

class DocumentRelevance(BaseModel):
    """单个文档的重排序评分。"""

    relevance_score: float = Field(
        description=(
            "文档与查询的相关性评分 (0.0-1.0)：\n"
            "0.0 = 完全无关\n"
            "0.5 = 部分相关，包含一些有用信息\n"
            "0.8 = 高度相关，包含关键信息\n"
            "1.0 = 完美匹配，直接且完整地回答了问题"
        ),
    )
    reasoning: str = Field(
        description="简要分析该文档与查询的关联，指出文档中的关键信息",
    )


# ---------------------------------------------------------------------------
# 重排序器
# ---------------------------------------------------------------------------

class LLMReranker:
    """基于 LLM 的文档重排序器（并发版）。

    工作流程：
        1. 使用线程池对所有文档并发调用 LLM 评分
        2. 过滤掉低于阈值的文档
        3. 按分数降序排列，截取前 top_k 个

    Attributes:
        _llm:       ChatOpenAI 实例。
        _top_k:     最终保留的文档数量。
        _threshold: 相关性过滤阈值。
    """

    _RERANK_PROMPT = ChatPromptTemplate.from_messages([
        (
            "system",
            "你是一个 RAG 检索结果评分器。\n"
            "请评估下面这段检索到的文本与查询的相关程度。\n\n"
            "评分指南：\n"
            "- 仅依据文本内容与查询的实际关联度评分\n"
            "- 提供直接答案的文本给高分\n"
            "- 仅包含部分相关信息的文本给中等分\n"
            "- 与查询无关的文本给低分\n"
            "请用 JSON 格式回答。",
        ),
        (
            "human",
            "查询：{query}\n\n"
            "检索到的文本：\n\"\"\"\n{document}\n\"\"\"",
        ),
    ])

    def __init__(self, config: RAGConfig) -> None:
        self._llm = ChatOpenAI(
            model=config.llm_model_name,
            openai_api_key=config.openai_api_key,
            openai_api_base=config.openai_base_url,
            temperature=0,
        )
        self._top_k: int = config.reranker_top_k
        self._threshold: float = config.grader_relevance_threshold

    def _score_document(self, query: str, document: Document) -> DocumentRelevance:
        """对单个文档评分。"""
        chain = self._RERANK_PROMPT | self._llm.with_structured_output(DocumentRelevance)
        return chain.invoke({
            "query": query,
            "document": document.page_content,
        })

    def rerank(
        self,
        query: str,
        documents: list[Document],
        top_k: int | None = None,
    ) -> list[Document]:
        """对文档列表做并发 LLM 重排序，过滤低质量文档，返回 top_k 个最相关的。

        Args:
            query:     用户查询。
            documents: 待排序的文档列表。
            top_k:     返回的文档数量；为 None 时使用配置默认值。

        Returns:
            按相关性降序排列的前 top_k 个文档（已过滤低分文档）。
        """
        k: int = top_k if top_k is not None else self._top_k

        if len(documents) <= k:
            logger.info("文档数 (%d) <= top_k (%d)，跳过重排序", len(documents), k)
            return documents

        # ---- 并发评分 ----
        scored: list[tuple[Document, float]] = []

        def _score_one(doc: Document) -> tuple[Document, float]:
            result = self._score_document(query, doc)
            return doc, result.relevance_score

        with ThreadPoolExecutor(max_workers=min(len(documents), 10)) as executor:
            futures = {executor.submit(_score_one, doc): doc for doc in documents}
            for future in as_completed(futures):
                try:
                    doc, score = future.result()
                    scored.append((doc, score))
                    logger.debug("Rerank score=%.2f: %s...", score, doc.page_content[:50])
                except Exception:
                    # 单个文档评分失败不阻塞整体
                    failed_doc = futures[future]
                    logger.warning("文档评分失败，跳过: %s...", failed_doc.page_content[:50])

        # ---- 过滤 + 排序 ----
        # 先按分数降序
        scored.sort(key=lambda x: x[1], reverse=True)

        # 过滤低于阈值的文档
        filtered = [(doc, s) for doc, s in scored if s >= self._threshold]

        # 如果过滤后没有文档通过，保留评分最高的 top_k 个（降级策略）
        if not filtered and scored:
            logger.warning("所有文档评分低于阈值 (%.2f)，降级保留 top_%d", self._threshold, k)
            filtered = scored[:k]

        reranked = [doc for doc, _ in filtered[:k]]

        logger.info(
            "重排序完成: %d → %d 文档 (top scores: %s)",
            len(documents),
            len(reranked),
            [f"{s:.2f}" for _, s in filtered[:k]],
        )
        return reranked
