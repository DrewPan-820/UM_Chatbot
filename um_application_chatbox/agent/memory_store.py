"""
agent.memory_store
~~~~~~~~~~~~~~~~~~~

基于 Weaviate 的长期记忆持久化层。
支持语义检索、访问追踪、TTL 自动清理。
"""

from __future__ import annotations

import logging
import threading
import uuid as _uuid
from datetime import datetime, timezone
from typing import Any

import weaviate
import weaviate.auth
from weaviate.classes.config import Configure, DataType, Property
from weaviate.classes.query import Filter, Sort

from langchain_openai import OpenAIEmbeddings
from rag_engine.config import get_config
from rag_engine.vector_store.retriever import HTTPEmbeddingClient, HTTPEmbeddingsAdapter

logger = logging.getLogger(__name__)


class WeaviateMemoryStore:
    """Weaviate-backed 长期记忆存储。"""

    def __init__(self) -> None:
        from django.conf import settings

        config = get_config()
        self._collection_name: str = getattr(settings, "MEMORY_WEAVIATE_COLLECTION", "UserMemory")
        self._max_per_user: int = getattr(settings, "MEMORY_MAX_PER_USER", 100)
        self._search_limit: int = getattr(settings, "MEMORY_SEARCH_LIMIT", 5)

        _http_emb = HTTPEmbeddingClient(config)
        if _http_emb.configured:
            self._embeddings = HTTPEmbeddingsAdapter(_http_emb)
            logger.info("MemoryStore embedding backend: local HTTP (%s)", config.embedding_api_base)
        else:
            self._embeddings = OpenAIEmbeddings(
                model=config.embedding_model_name,
                openai_api_key=config.openai_api_key,
                openai_api_base=config.openai_base_url,
                check_embedding_ctx_length=False,
            )

        self._client: weaviate.WeaviateClient = weaviate.connect_to_weaviate_cloud(
            cluster_url=config.weaviate_url,
            auth_credentials=weaviate.auth.AuthApiKey(config.weaviate_api_key),
        )
        self._ensure_collection()
        logger.info("WeaviateMemoryStore initialized (collection=%s)", self._collection_name)

    def _ensure_collection(self) -> None:
        if self._client.collections.exists(self._collection_name):
            return
        self._client.collections.create(
            name=self._collection_name,
            vectorizer_config=Configure.Vectorizer.none(),
            properties=[
                Property(name="user_id", data_type=DataType.INT),
                Property(name="content", data_type=DataType.TEXT),
                Property(name="created_at", data_type=DataType.DATE),
                Property(name="last_accessed_at", data_type=DataType.DATE),
                Property(name="access_count", data_type=DataType.INT),
            ],
        )
        logger.info("Created Weaviate collection: %s", self._collection_name)

    def _collection(self):
        return self._client.collections.get(self._collection_name)

    def _embed(self, text: str) -> list[float]:
        return self._embeddings.embed_query(text)

    def create(self, user_id: int, content: str) -> str:
        now = datetime.now(timezone.utc).isoformat()
        mem_id = str(_uuid.uuid4())
        vector = self._embed(content)
        self._collection().data.insert(
            uuid=mem_id,
            properties={
                "user_id": user_id,
                "content": content,
                "created_at": now,
                "last_accessed_at": now,
                "access_count": 0,
            },
            vector=vector,
        )
        self._enforce_limit(user_id)
        return mem_id

    def update(self, memory_id: str, content: str) -> None:
        vector = self._embed(content)
        self._collection().data.update(
            uuid=memory_id,
            properties={
                "content": content,
                "last_accessed_at": datetime.now(timezone.utc).isoformat(),
            },
            vector=vector,
        )

    def delete(self, memory_id: str) -> None:
        self._collection().data.delete_by_id(memory_id)

    def search(self, user_id: int, query: str, limit: int | None = None) -> list[dict[str, Any]]:
        limit = limit or self._search_limit
        vector = self._embed(query)
        results = self._collection().query.near_vector(
            near_vector=vector,
            filters=Filter.by_property("user_id").equal(user_id),
            limit=limit,
            return_properties=["content", "access_count", "last_accessed_at"],
            return_metadata=["distance"],
        )
        memories = []
        for obj in results.objects:
            memories.append({
                "memory_id": str(obj.uuid),
                "content": obj.properties.get("content", ""),
            })
            try:
                self._collection().data.update(
                    uuid=obj.uuid,
                    properties={
                        "access_count": (obj.properties.get("access_count") or 0) + 1,
                        "last_accessed_at": datetime.now(timezone.utc).isoformat(),
                    },
                )
            except Exception:
                pass
        return memories

    def count(self, user_id: int) -> int:
        result = self._collection().aggregate.over_all(
            filters=Filter.by_property("user_id").equal(user_id),
            total_count=True,
        )
        return result.total_count or 0

    def delete_all(self, user_id: int) -> int:
        cnt = self.count(user_id)
        if cnt > 0:
            self._collection().data.delete_many(
                where=Filter.by_property("user_id").equal(user_id),
            )
        return cnt

    def delete_stale(self, stale_days: int, min_access: int) -> int:
        from datetime import timedelta
        cutoff = (datetime.now(timezone.utc) - timedelta(days=stale_days)).isoformat()
        result = self._collection().data.delete_many(
            where=(
                Filter.by_property("last_accessed_at").less_than(cutoff)
                & Filter.by_property("access_count").less_than(min_access)
            ),
        )
        deleted = getattr(result, "successful", 0)
        logger.info("delete_stale: removed %d memories (older than %d days, access < %d)", deleted, stale_days, min_access)
        return deleted

    def _enforce_limit(self, user_id: int) -> None:
        cnt = self.count(user_id)
        if cnt <= self._max_per_user:
            return
        excess = cnt - self._max_per_user
        oldest = self._collection().query.fetch_objects(
            filters=Filter.by_property("user_id").equal(user_id),
            limit=excess,
            sort=Sort.by_property("created_at", ascending=True),
            return_properties=[],
        )
        for obj in oldest.objects:
            self._collection().data.delete_by_id(obj.uuid)
        logger.info("enforce_limit: removed %d oldest memories for user %d", excess, user_id)


_instance: WeaviateMemoryStore | None = None
_lock = threading.Lock()


def get_memory_store() -> WeaviateMemoryStore:
    global _instance
    if _instance is None:
        with _lock:
            if _instance is None:
                _instance = WeaviateMemoryStore()
    return _instance
