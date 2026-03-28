"""
agent.tools.memory
~~~~~~~~~~~~~~~~~~~

长期记忆工具：基于 Weaviate 持久化存储实现跨会话语义记忆。
"""

from __future__ import annotations

import logging
from typing import Any, Literal, Optional

from langchain_core.tools import tool
from langgraph.config import get_config

logger = logging.getLogger(__name__)


def _get_user_id() -> int | None:
    try:
        config = get_config()
        return (config.get("configurable") or {}).get("user_id")
    except RuntimeError:
        return None


@tool
def manage_memory(
    content: str,
    action: Literal["create", "update", "delete"] = "create",
    memory_id: Optional[str] = None,
) -> dict[str, Any]:
    """管理用户的长期记忆（创建、更新、删除）。

    在以下情况主动调用此工具：
    1. 用户表达了留学偏好或倾向（如"我更想读研究型硕士"、"我对学费比较敏感"）
    2. 用户明确要求你"记住"某些内容
    3. 观察到用户的重要决策变化（如"我改主意了，不想申CS了"）
    4. 用户提到的非结构化上下文（如"我男朋友也在UM"、"我想毕业后留在马来西亚工作"）

    **不要**用此工具保存 GPA、语言成绩、学历等结构化信息——那些请用 update_user_profile。

    Args:
        content: 要保存的记忆内容
        action: "create"（新建）、"update"（更新已有记忆）、"delete"（删除）
        memory_id: 更新或删除时需要提供的记忆 ID
    """
    from agent.memory_store import get_memory_store

    user_id = _get_user_id()
    if not user_id:
        logger.warning("manage_memory: config 中未找到 user_id")
        return {"error": "未获取到用户身份。"}

    try:
        store = get_memory_store()

        if action == "create":
            new_id = store.create(user_id, content)
            logger.info("manage_memory: CREATE user_id=%s id=%s", user_id, new_id)
            return {"message": "已保存记忆", "memory_id": new_id}

        elif action == "update":
            if not memory_id:
                return {"error": "更新记忆需要提供 memory_id。"}
            store.update(memory_id, content)
            logger.info("manage_memory: UPDATE user_id=%s id=%s", user_id, memory_id)
            return {"message": "已更新记忆", "memory_id": memory_id}

        elif action == "delete":
            if not memory_id:
                return {"error": "删除记忆需要提供 memory_id。"}
            store.delete(memory_id)
            logger.info("manage_memory: DELETE user_id=%s id=%s", user_id, memory_id)
            return {"message": "已删除记忆", "memory_id": memory_id}

        return {"error": f"不支持的操作: {action}"}
    except Exception:
        logger.exception("manage_memory 执行失败")
        return {"error": "记忆操作失败，请稍后重试。"}


@tool
def search_memory(
    query: str,
    limit: int = 5,
) -> dict[str, Any]:
    """搜索用户之前保存的长期记忆。

    当需要回忆用户之前提到过的偏好、倾向或上下文时调用此工具。
    例如用户问"你还记得我之前说的吗"、"我上次跟你说过的"等场景。

    Args:
        query: 搜索关键词或语义描述
        limit: 最多返回条数（默认 5）
    """
    from agent.memory_store import get_memory_store

    user_id = _get_user_id()
    if not user_id:
        logger.warning("search_memory: config 中未找到 user_id")
        return {"memories": [], "message": "未获取到用户身份。"}

    try:
        store = get_memory_store()
        memories = store.search(user_id, query, limit)
        logger.info("search_memory: user_id=%s query='%s' found=%d", user_id, query[:50], len(memories))
        return {
            "memories": memories,
            "count": len(memories),
            "message": f"找到 {len(memories)} 条相关记忆" if memories else "暂无相关记忆",
        }
    except Exception:
        logger.exception("search_memory 搜索失败")
        return {"memories": [], "message": "记忆搜索失败。"}
