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
