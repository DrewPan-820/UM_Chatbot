"""
rag_engine.data_pipeline.tagger
~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~

入库时自动为 chunk 打标签（faculty / programme / scope / doc_type）。

分两层以节省 token：
1. 文档级标签（faculty / programme / doc_type）：取前几个 chunk 拼接，调一次 LLM。
2. chunk 级标签（scope）：每 batch_size 个 chunk 一组，批量提取。

如果管理员上传时已手动指定 faculty / programme，则跳过文档级推断。
"""

from __future__ import annotations

import logging
from typing import Any

from langchain_core.documents import Document
from langchain_core.prompts import ChatPromptTemplate
from langchain_openai import ChatOpenAI
from pydantic import BaseModel, Field

from rag_engine.config import RAGConfig, get_config

logger = logging.getLogger(__name__)

VALID_SCOPES = ("admission", "fees", "curriculum", "scholarship", "campus_life", "general")
VALID_DOC_TYPES = ("handbook", "policy", "faq", "brochure", "form", "other")


class DocumentTags(BaseModel):
    """文档级标签。"""
    faculty: str = Field(default="", description="学院英文名，例如 Faculty of Computer Science & IT；若无法判断则为空")
    programme: str = Field(default="", description="专业/项目名称，例如 Master of Data Science；若无法判断则为空")
    doc_type: str = Field(default="other", description=f"文档类型，必须是 {VALID_DOC_TYPES} 之一")


class ChunkScopes(BaseModel):
    """一批 chunk 的 scope 标签。"""
    scopes: list[str] = Field(
        description=(
            f"与输入 chunks 一一对应的 scope 列表，每个值必须是 {VALID_SCOPES} 之一"
        ),
    )


_DOC_TAG_PROMPT = ChatPromptTemplate.from_messages([
    (
        "system",
        "You are a document classifier for University of Malaya (UM) documents.\n"
        "Given the first few paragraphs of a PDF, extract:\n"
        "- faculty: the faculty name in English (e.g. 'Faculty of Computer Science & IT'). "
        "Leave empty if not determinable.\n"
        "- programme: the specific programme/course (e.g. 'Master of Data Science'). "
        "Leave empty if not determinable.\n"
        "- doc_type: one of {doc_types}\n\n"
        "Respond in JSON.",
    ),
    ("human", "Document text:\n\"\"\"\n{text}\n\"\"\""),
])

_SCOPE_PROMPT = ChatPromptTemplate.from_messages([
    (
        "system",
        "You are a paragraph classifier for University of Malaya documents.\n"
        "For each chunk below, assign a scope label from: {scopes}.\n"
        "Return a JSON object with a single field 'scopes': a list of strings, "
        "one per chunk, in the same order.\n"
        "- admission: 录取要求、申请条件、截止日期\n"
        "- fees: 学费、费用、缴费\n"
        "- curriculum: 课程设置、学分、选课\n"
        "- scholarship: 奖学金、助学金\n"
        "- campus_life: 住宿、设施、社团\n"
        "- general: 其他/综合信息",
    ),
    ("human", "Chunks:\n{chunks_text}"),
])


def _build_llm(config: RAGConfig) -> ChatOpenAI:
    return ChatOpenAI(
        model=config.llm_model_name,
        openai_api_key=config.openai_api_key,
        openai_api_base=config.openai_base_url,
        temperature=0,
    )


def extract_document_tags(
    chunks: list[Document],
    config: RAGConfig | None = None,
    *,
    preset_faculty: str = "",
    preset_programme: str = "",
) -> DocumentTags:
    """提取文档级标签。

    如果 preset_faculty 和 preset_programme 都已指定，则只推断 doc_type。
    """
    if config is None:
        config = get_config()

    sample_text = "\n\n".join(
        c.page_content for c in chunks[:3]
    )[:3000]

    llm = _build_llm(config)
    chain = _DOC_TAG_PROMPT | llm.with_structured_output(DocumentTags)
    try:
        tags: DocumentTags = chain.invoke({
            "text": sample_text,
            "doc_types": ", ".join(VALID_DOC_TYPES),
        })
    except Exception:
        logger.exception("文档级标签提取失败，使用默认值")
        tags = DocumentTags()

    if preset_faculty:
        tags = DocumentTags(
            faculty=preset_faculty,
            programme=tags.programme if not preset_programme else preset_programme,
            doc_type=tags.doc_type,
        )
    elif preset_programme:
        tags = DocumentTags(
            faculty=tags.faculty,
            programme=preset_programme,
            doc_type=tags.doc_type,
        )

    if tags.doc_type not in VALID_DOC_TYPES:
        tags = DocumentTags(faculty=tags.faculty, programme=tags.programme, doc_type="other")

    logger.info(
        "文档级标签: faculty=%s, programme=%s, doc_type=%s",
        tags.faculty or "(empty)", tags.programme or "(empty)", tags.doc_type,
    )
    return tags


def tag_chunk_scopes(
    chunks: list[Document],
    config: RAGConfig | None = None,
) -> list[str]:
    """批量提取每个 chunk 的 scope 标签。"""
    if config is None:
        config = get_config()

    batch_size = config.tagging_batch_size
    llm = _build_llm(config)
    chain = _SCOPE_PROMPT | llm.with_structured_output(ChunkScopes)

    all_scopes: list[str] = []

    for i in range(0, len(chunks), batch_size):
        batch = chunks[i : i + batch_size]
        numbered = "\n---\n".join(
            f"[Chunk {j}] {c.page_content[:500]}"
            for j, c in enumerate(batch)
        )
        try:
            result: ChunkScopes = chain.invoke({
                "chunks_text": numbered,
                "scopes": ", ".join(VALID_SCOPES),
            })
            scopes = result.scopes
        except Exception:
            logger.exception("Chunk scope 提取失败 (batch %d-%d)，使用 general", i, i + len(batch))
            scopes = ["general"] * len(batch)

        if len(scopes) < len(batch):
            scopes.extend(["general"] * (len(batch) - len(scopes)))
        scopes = [s if s in VALID_SCOPES else "general" for s in scopes[:len(batch)]]
        all_scopes.extend(scopes)

    return all_scopes


def tag_chunks(
    chunks: list[Document],
    config: RAGConfig | None = None,
    *,
    preset_faculty: str = "",
    preset_programme: str = "",
) -> tuple[list[Document], DocumentTags]:
    """完整标签流程：文档级 + chunk 级，写入每个 chunk 的 metadata。

    Returns:
        (tagged_chunks, doc_tags)
    """
    if config is None:
        config = get_config()

    doc_tags = extract_document_tags(
        chunks, config,
        preset_faculty=preset_faculty,
        preset_programme=preset_programme,
    )

    scopes = tag_chunk_scopes(chunks, config)

    for chunk, scope in zip(chunks, scopes):
        meta = chunk.metadata or {}
        meta["faculty"] = doc_tags.faculty
        meta["programme"] = doc_tags.programme
        meta["doc_type"] = doc_tags.doc_type
        meta["scope"] = scope
        chunk.metadata = meta

    logger.info("已为 %d 个 chunk 打上标签", len(chunks))
    return chunks, doc_tags
