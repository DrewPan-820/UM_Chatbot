"""
chat_api.chat_history
~~~~~~~~~~~~~~~~~~~~~~

聊天记录持久化服务：MySQL 存储 + Redis 缓存。
"""

from __future__ import annotations

import json
import logging
from typing import Any

from django.conf import settings
from django.core.cache import cache

from chat_api.models import ChatMessage, ChatSession

logger = logging.getLogger(__name__)

_MAX_MESSAGES = getattr(settings, "CHAT_MAX_MESSAGES_PER_SESSION", 20)
_REDIS_TTL = getattr(settings, "CHAT_REDIS_TTL_SECONDS", 3600)


def _cache_key(session_id: str) -> str:
    return f"chat:session:{session_id}:messages"


def ensure_session(session_id: str, user_id: int) -> ChatSession:
    session, _ = ChatSession.objects.get_or_create(
        id=session_id,
        defaults={"user_id": user_id},
    )
    return session


def save_user_message(session_id: str, user_id: int, content: str) -> None:
    session = ensure_session(session_id, user_id)
    ChatMessage.objects.create(session=session, role="user", content=content)
    session.save(update_fields=["updated_at"])
    _trim_and_cache(session_id)


def save_assistant_message(
    session_id: str,
    content: str,
    agent_steps: list[dict[str, Any]] | None = None,
    sources: list[dict[str, Any]] | None = None,
) -> None:
    try:
        session = ChatSession.objects.get(id=session_id)
    except ChatSession.DoesNotExist:
        logger.warning("save_assistant_message: session %s not found", session_id)
        return
    ChatMessage.objects.create(
        session=session,
        role="assistant",
        content=content,
        agent_steps=agent_steps or [],
        sources=sources or [],
    )
    session.save(update_fields=["updated_at"])
    _trim_and_cache(session_id)


def _trim_and_cache(session_id: str) -> None:
    """保留最近 N 条消息，删除多余的，然后刷新 Redis 缓存。"""
    msgs = ChatMessage.objects.filter(session_id=session_id).order_by("-created_at")
    ids_to_keep = list(msgs.values_list("id", flat=True)[:_MAX_MESSAGES])
    deleted, _ = msgs.exclude(id__in=ids_to_keep).delete()
    if deleted:
        logger.info("trimmed %d old messages from session %s", deleted, session_id)
    _refresh_cache(session_id)


def _refresh_cache(session_id: str) -> None:
    """将最近 N 条消息写入 Redis 缓存。"""
    msgs = (
        ChatMessage.objects.filter(session_id=session_id)
        .order_by("created_at")
        .values("role", "content", "agent_steps", "sources", "created_at")[:_MAX_MESSAGES]
    )
    serialized = [
        {
            "role": m["role"],
            "content": m["content"],
            "agent_steps": m["agent_steps"],
            "sources": m["sources"],
            "created_at": m["created_at"].isoformat(),
        }
        for m in msgs
    ]
    try:
        cache.set(_cache_key(session_id), json.dumps(serialized, ensure_ascii=False), _REDIS_TTL)
    except Exception:
        logger.debug("Redis cache write failed for session %s", session_id, exc_info=True)


def load_history(session_id: str) -> list[dict[str, Any]]:
    """加载聊天历史，先查 Redis，miss 再查 MySQL。"""
    try:
        cached = cache.get(_cache_key(session_id))
        if cached:
            return json.loads(cached)
    except Exception:
        pass

    msgs = (
        ChatMessage.objects.filter(session_id=session_id)
        .order_by("created_at")
        .values("role", "content", "agent_steps", "sources", "created_at")[:_MAX_MESSAGES]
    )
    result = [
        {
            "role": m["role"],
            "content": m["content"],
            "agent_steps": m["agent_steps"],
            "sources": m["sources"],
            "created_at": m["created_at"].isoformat(),
        }
        for m in msgs
    ]
    if result:
        try:
            cache.set(_cache_key(session_id), json.dumps(result, ensure_ascii=False), _REDIS_TTL)
        except Exception:
            pass
    return result


def list_sessions(user_id: int, limit: int = 20) -> list[dict[str, Any]]:
    """获取用户的会话列表。"""
    sessions = (
        ChatSession.objects.filter(user_id=user_id)
        .order_by("-updated_at")
        .values("id", "title", "created_at", "updated_at")[:limit]
    )
    return [
        {
            "session_id": s["id"],
            "title": s["title"],
            "created_at": s["created_at"].isoformat(),
            "updated_at": s["updated_at"].isoformat(),
        }
        for s in sessions
    ]


def clear_all_history(user_id: int) -> tuple[int, int]:
    """清空指定用户的所有聊天短期记忆（会话 + 消息 + Redis 缓存）。"""
    session_ids = list(
        ChatSession.objects.filter(user_id=user_id).values_list("id", flat=True)
    )
    if not session_ids:
        return 0, 0

    message_count = ChatMessage.objects.filter(session_id__in=session_ids).count()
    session_count = len(session_ids)

    ChatSession.objects.filter(id__in=session_ids).delete()

    for session_id in session_ids:
        try:
            cache.delete(_cache_key(session_id))
        except Exception:
            logger.debug(
                "Redis cache delete failed for session %s",
                session_id,
                exc_info=True,
            )

    return session_count, message_count
