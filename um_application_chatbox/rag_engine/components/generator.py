"""
rag_engine.components.generator
~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~

结构化生成器：使用 Chain-of-Thought (CoT) 推理 + 结构化输出。

借鉴 RAG-Challenge-2 的 Structured Output Prompting 策略：
- 强制模型先进行逐步分析（step_by_step_analysis）
- 再给出结论性回答（answer）
- 附带置信度评分（confidence）
- 这样可以显著减少幻觉、提高回答质量
"""

from __future__ import annotations

import logging
from typing import Any

from langchain_core.documents import Document
from langchain_core.messages import AIMessage, BaseMessage, HumanMessage
from langchain_core.prompts import ChatPromptTemplate, MessagesPlaceholder
from langchain_openai import ChatOpenAI
from pydantic import BaseModel, Field

from rag_engine.config import RAGConfig

logger: logging.Logger = logging.getLogger(__name__)


# ---------------------------------------------------------------------------
# Pydantic 结构化输出模型
# ---------------------------------------------------------------------------

class StructuredAnswer(BaseModel):
    """带推理过程的结构化回答。"""

    step_by_step_analysis: str = Field(
        description=(
            "逐步分析过程（至少 3 个步骤）：\n"
            "1. 先识别用户问题的核心意图\n"
            "2. 分析参考资料中哪些内容与问题相关\n"
            "3. 综合分析得出结论\n"
            "如果参考资料中没有相关信息，也要说明。"
        ),
    )
    answer: str = Field(
        description=(
            "基于逐步分析给出的最终回答。\n"
            "- 要求条理清晰、语言专业\n"
            "- 仅基于参考资料回答，不编造\n"
            "- 如果无法回答，诚实告知"
        ),
    )
    confidence: float = Field(
        description=(
            "对回答的置信度 (0.0-1.0)：\n"
            "0.0 = 完全没有把握，参考资料中无相关信息\n"
            "0.5 = 有一定依据，但不够完整\n"
            "1.0 = 非常确信，参考资料中有明确答案"
        ),
    )


# ---------------------------------------------------------------------------
# 生成器
# ---------------------------------------------------------------------------

# 结构化生成的 system prompt
_STRUCTURED_SYSTEM_TEMPLATE: str = (
    "你是一位专业的留学申请顾问 AI 助手。\n"
    "请根据以下参考资料回答用户的问题。\n\n"
    "回答要求：\n"
    "1. 先进行逐步分析（step_by_step_analysis），梳理参考资料中的关键信息\n"
    "2. 再给出结论性回答（answer），要求条理清晰、专业\n"
    "3. 最后评估置信度（confidence）\n"
    "4. 仅基于参考资料回答，不要编造内容\n"
    "5. 如果参考资料中没有相关信息，诚实告知并给出低置信度\n"
    "6. 可以参考用户画像做个性化建议；若用户画像缺失，不能臆造\n\n"
    "用户画像:\n{user_profile}\n\n"
    "参考资料:\n{context}\n\n"
    "回复的语言为中文"
)

_STRUCTURED_PROMPT = ChatPromptTemplate.from_messages([
    ("system", _STRUCTURED_SYSTEM_TEMPLATE),
    MessagesPlaceholder(variable_name="chat_history", optional=True),
    ("human", "{question}"),
])

# 闲聊 prompt
_CHITCHAT_SYSTEM_TEMPLATE: str = (
    "你是一位友好的留学申请顾问 AI 助手。\n"
    "用户的问题与留学申请无关，请友好地回复，\n"
    "并引导用户提出留学申请相关的问题。\n"
    "回复的语言为中文。"
)

_CHITCHAT_PROMPT = ChatPromptTemplate.from_messages([
    ("system", _CHITCHAT_SYSTEM_TEMPLATE),
    MessagesPlaceholder(variable_name="chat_history", optional=True),
    ("human", "{question}"),
])


class StructuredGenerator:
    """带 CoT 推理的结构化生成器。

    Attributes:
        _llm: ChatOpenAI 实例。
    """

    def __init__(self, config: RAGConfig) -> None:
        self._llm = ChatOpenAI(
            model=config.llm_model_name,
            openai_api_key=config.openai_api_key,
            openai_api_base=config.openai_base_url,
            temperature=0,
        )

    @staticmethod
    def _convert_chat_history(
        chat_history: list[dict[str, str]] | None,
    ) -> list[BaseMessage]:
        """将前端 dict 格式对话历史转换为 LangChain Message 对象。"""
        messages: list[BaseMessage] = []
        for msg in (chat_history or []):
            role = msg.get("role", "user")
            content = msg.get("content", "")
            if role in ("user", "human"):
                messages.append(HumanMessage(content=content))
            elif role in ("assistant", "ai"):
                messages.append(AIMessage(content=content))
        return messages

    @staticmethod
    def format_context(documents: list[Document]) -> str:
        """将文档列表拼接为上下文字符串。"""
        if not documents:
            return "（暂无相关参考资料）"
        return "\n\n---\n\n".join(doc.page_content for doc in documents)

    def generate(
        self,
        question: str,
        documents: list[Document],
        chat_history: list[dict[str, str]] | None = None,
        user_profile: dict[str, Any] | None = None,
    ) -> StructuredAnswer:
        """基于检索文档生成结构化回答。

        Args:
            question:     用户问题。
            documents:    检索到的参考文档。
            chat_history: 可选的对话历史。

        Returns:
            StructuredAnswer: 包含推理过程、回答和置信度。
        """
        context = self.format_context(documents)
        lc_history = self._convert_chat_history(chat_history)

        chain = _STRUCTURED_PROMPT | self._llm.with_structured_output(StructuredAnswer)
        result: StructuredAnswer = chain.invoke({
            "context": context,
            "chat_history": lc_history,
            "question": question,
            "user_profile": user_profile or {"note": "暂无用户画像"},
        })

        logger.info(
            "结构化生成完毕: confidence=%.2f, answer_len=%d",
            result.confidence,
            len(result.answer),
        )
        return result

    def chitchat(
        self,
        question: str,
        chat_history: list[dict[str, str]] | None = None,
    ) -> str:
        """处理闲聊类问题。

        Args:
            question:     用户问题。
            chat_history: 可选的对话历史。

        Returns:
            str: 闲聊回复文本。
        """
        lc_history = self._convert_chat_history(chat_history)

        from langchain_core.output_parsers import StrOutputParser

        chain = _CHITCHAT_PROMPT | self._llm | StrOutputParser()
        result: str = chain.invoke({
            "chat_history": lc_history,
            "question": question,
        })

        logger.info("闲聊回复生成完毕 (长度=%d)", len(result))
        return result
