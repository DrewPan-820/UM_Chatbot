from __future__ import annotations

import uuid

from django.conf import settings
from django.db import models


class ResumeParseJob(models.Model):
    """用户文件解析任务。"""

    class Status(models.TextChoices):
        UPLOADED = "uploaded", "uploaded"
        PROCESSING = "processing", "processing"
        NEEDS_CONFIRMATION = "needs_confirmation", "needs_confirmation"
        COMPLETED = "completed", "completed"
        FAILED = "failed", "failed"

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="resume_jobs")
    original_filename = models.CharField(max_length=255)
    stored_filename = models.CharField(max_length=255)
    status = models.CharField(max_length=32, choices=Status.choices, default=Status.UPLOADED)
    extracted_profile = models.JSONField(default=dict, blank=True)
    field_confidence = models.JSONField(default=dict, blank=True)
    missing_fields = models.JSONField(default=list, blank=True)
    extraction_confidence = models.FloatField(default=0.0)
    extraction_method = models.CharField(max_length=32, default="rule")
    error_message = models.TextField(blank=True, default="")
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)


class UserProfile(models.Model):
    """用户画像当前快照。"""

    user = models.OneToOneField(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="profile")
    profile_data = models.JSONField(default=dict, blank=True)
    source = models.CharField(max_length=32, default="manual")
    updated_at = models.DateTimeField(auto_now=True)


class ProfileVersion(models.Model):
    """用户画像历史版本。"""

    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="profile_versions")
    profile_data = models.JSONField(default=dict, blank=True)
    source = models.CharField(max_length=32, default="manual")
    created_at = models.DateTimeField(auto_now_add=True)


class ChatSession(models.Model):
    """聊天会话。"""

    id = models.CharField(max_length=64, primary_key=True)
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="chat_sessions")
    title = models.CharField(max_length=128, default="新对话")
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["-updated_at"]


class ChatMessage(models.Model):
    """聊天消息（用户可见的内容，不含内部 tool 调用细节）。"""

    session = models.ForeignKey(ChatSession, on_delete=models.CASCADE, related_name="messages")
    role = models.CharField(max_length=16)
    content = models.TextField(default="")
    agent_steps = models.JSONField(default=list, blank=True)
    sources = models.JSONField(default=list, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["created_at"]


class KnowledgeDocument(models.Model):
    """管理员维护的知识库文档台账。"""

    class Status(models.TextChoices):
        ACTIVE = "active", "active"
        DELETED = "deleted", "deleted"

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    uploader = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        related_name="knowledge_documents",
        null=True,
        blank=True,
    )
    filename = models.CharField(max_length=255)
    file_hash = models.CharField(max_length=64, db_index=True)
    stored_path = models.CharField(max_length=512)
    chunk_count = models.IntegerField(default=0)
    vector_count = models.IntegerField(default=0)
    faculty = models.CharField(max_length=255, blank=True, default="")
    programme = models.CharField(max_length=255, blank=True, default="")
    status = models.CharField(max_length=16, choices=Status.choices, default=Status.ACTIVE)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["-updated_at"]


class KnowledgeParentChunk(models.Model):
    """Parent chunk 原文存储（Parent-Child Chunking 策略）。

    child chunk 向量化存入 Weaviate，parent 原文存在此表，
    检索时通过 parent_id 回溯获取完整上下文。
    """

    parent_id = models.CharField(max_length=128, primary_key=True)
    doc_id = models.CharField(max_length=64, db_index=True)
    content = models.TextField()
    chunk_index = models.IntegerField(default=0)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["chunk_index"]
