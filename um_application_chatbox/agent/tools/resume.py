"""
agent.tools.resume
~~~~~~~~~~~~~~~~~~~

简历解析工具：触发已上传简历的解析流程，
返回结构化画像草稿与已有画像的 diff 供 Agent / 前端做冲突解决。
"""

from __future__ import annotations

import logging
from typing import Annotated, Any

from langchain_core.runnables import RunnableConfig
from langchain_core.tools import InjectedToolArg, tool
from langgraph.types import interrupt

logger = logging.getLogger(__name__)


def _diff_language_tests(
    existing_tests: list[dict[str, Any]],
    new_tests: list[dict[str, Any]],
) -> tuple[list[dict], dict[str, dict]]:
    """逐条对比 language_tests 数组。

    Returns:
        (merged_tests, conflicts):
        - merged_tests: 合并后的数组（无冲突项已直接追加）
        - conflicts: {display_key: {"current": ..., "from_resume": ..., "_test_type": ...}}
    """
    merged = list(existing_tests)
    existing_map = {}
    for i, entry in enumerate(merged):
        tt = str(entry.get("test_type", "")).upper()
        if tt:
            existing_map[tt] = i

    conflicts: dict[str, dict] = {}
    for new_entry in new_tests:
        tt = str(new_entry.get("test_type", "")).upper()
        if not tt:
            continue
        new_score = new_entry.get("score")
        display_key = f"{new_entry.get('test_type', tt)} 成绩"

        if tt in existing_map:
            idx = existing_map[tt]
            old_score = merged[idx].get("score")
            if old_score is not None and str(old_score).strip() != str(new_score).strip():
                conflicts[display_key] = {
                    "current": old_score,
                    "from_resume": new_score,
                    "_test_type": new_entry.get("test_type", tt),
                }
            else:
                merged[idx]["score"] = new_score
                if new_entry.get("test_date"):
                    merged[idx]["test_date"] = new_entry["test_date"]
        else:
            merged.append(new_entry)
            existing_map[tt] = len(merged) - 1

    return merged, conflicts


def _diff_profiles(
    existing: dict[str, Any],
    extracted: dict[str, Any],
) -> dict[str, Any]:
    """对比已有画像和简历提取结果，分为三类。

    对 language_tests 做逐条对比而非整体对比。

    Returns:
        {
            "auto_applied": {...},
            "conflicts":    {...},
            "unchanged":    {...},
            "merged_tests": [...],  # 合并后的 language_tests
        }
    """
    auto_applied: dict[str, Any] = {}
    conflicts: dict[str, Any] = {}
    unchanged: dict[str, Any] = {}

    skip_keys = {"_updated_at", "has_profile", "language_tests"}

    for key, new_val in extracted.items():
        if key in skip_keys:
            continue
        if not new_val and new_val != 0:
            continue

        old_val = existing.get(key)
        if not old_val and old_val != 0:
            auto_applied[key] = new_val
        elif str(old_val).strip() == str(new_val).strip():
            pass
        else:
            conflicts[key] = {"current": old_val, "from_resume": new_val}

    for key, old_val in existing.items():
        if key in skip_keys or key in extracted:
            continue
        if old_val or old_val == 0:
            unchanged[key] = old_val

    existing_tests = list(existing.get("language_tests") or [])
    new_tests = list(extracted.get("language_tests") or [])
    merged_tests, lang_conflicts = _diff_language_tests(existing_tests, new_tests)
    conflicts.update(lang_conflicts)

    return {
        "auto_applied": auto_applied,
        "conflicts": conflicts,
        "unchanged": unchanged,
        "merged_tests": merged_tests,
    }


def _apply_diff_with_interrupt(
    user_id: int,
    existing_data: dict[str, Any],
    extracted: dict[str, Any],
    confidence: float | None = None,
) -> dict[str, Any]:
    """对比画像 diff，自动追加新字段，冲突字段 interrupt 等待确认。"""
    from chat_api.models import ProfileVersion, UserProfile

    diff = _diff_profiles(existing_data, extracted)
    merged_tests = diff.get("merged_tests", [])

    auto_applied = diff["auto_applied"]
    has_new_tests = len(merged_tests) > len(existing_data.get("language_tests") or [])

    if auto_applied or has_new_tests:
        merged = existing_data.copy()
        merged.update(auto_applied)
        if not diff["conflicts"]:
            merged["language_tests"] = merged_tests
        profile_obj, _ = UserProfile.objects.get_or_create(
            user_id=user_id,
            defaults={"profile_data": {}, "source": "resume_agent"},
        )
        profile_obj.profile_data = merged
        profile_obj.source = "resume_agent"
        profile_obj.save(update_fields=["profile_data", "source", "updated_at"])
        ProfileVersion.objects.create(
            user_id=user_id,
            profile_data=merged,
            source="resume_auto_apply",
        )

    if diff["conflicts"]:
        normalized = {}
        for k, v in diff["conflicts"].items():
            entry = {"current": v["current"], "new": v["from_resume"]}
            if "_test_type" in v:
                entry["_test_type"] = v["_test_type"]
            normalized[k] = entry

        user_choice = interrupt({
            "type": "profile_conflict",
            "conflicts": normalized,
            "auto_applied": auto_applied,
        })
        if isinstance(user_choice, dict) and user_choice:
            current_obj = UserProfile.objects.filter(user_id=user_id).first()
            current_data = (current_obj.profile_data or {}) if current_obj else {}
            tests = list(current_data.get("language_tests") or merged_tests)

            for key, chosen_val in user_choice.items():
                conflict = normalized.get(key)
                if conflict and "_test_type" in conflict:
                    test_type = conflict["_test_type"]
                    found = False
                    for entry in tests:
                        if (entry.get("test_type") or "").upper() == test_type.upper():
                            entry["score"] = chosen_val
                            found = True
                            break
                    if not found:
                        tests.append({"test_type": test_type, "score": chosen_val})
                else:
                    current_data[key] = chosen_val

            current_data["language_tests"] = tests

            if current_obj:
                current_obj.profile_data = current_data
                current_obj.source = "resume_confirmed"
                current_obj.save(update_fields=["profile_data", "source", "updated_at"])
            else:
                UserProfile.objects.create(
                    user_id=user_id,
                    profile_data=current_data,
                    source="resume_confirmed",
                )
            ProfileVersion.objects.create(
                user_id=user_id,
                profile_data=current_data,
                source="resume_conflict_resolution",
            )

    return {
        "status": "completed",
        "auto_applied": auto_applied,
        "confidence": confidence,
        "message": "简历解析完成，画像已更新。" if (auto_applied or diff["conflicts"]) else "简历解析完成，画像无需更新。",
    }


@tool
def parse_resume(config: Annotated[RunnableConfig, InjectedToolArg]) -> dict[str, Any]:
    """解析当前用户最近上传的简历文件，返回结构化画像草稿。

    解析完成后会与已有画像对比：
    - 新字段自动追加到画像
    - 冲突字段（简历值 vs 已有值不同）需要用户确认
    - 已有字段中简历未涉及的部分保留不动

    适用场景：
    - 用户刚上传了简历，需要提取其中的个人信息
    - 用户要求重新解析简历

    此工具会自动查找用户最新的待解析任务并执行解析。
    如果用户没有上传过文件，会返回相应提示。

    Returns:
        解析结果字典，包含 diff 信息（auto_applied, conflicts, unchanged）。
    """
    from pathlib import Path

    from django.conf import settings

    from chat_api.models import ProfileVersion, ResumeParseJob, UserProfile

    user_id = (config.get("configurable") or {}).get("user_id")
    if not user_id:
        return {"error": "未获取到用户身份。"}

    job = (
        ResumeParseJob.objects.filter(user_id=user_id)
        .order_by("-created_at")
        .first()
    )

    if not job:
        return {
            "status": "no_file",
            "message": "用户尚未上传简历文件。请提示用户在左侧面板上传简历，或在聊天框点击附件图标上传（支持 PDF 格式）。",
        }

    if job.status == ResumeParseJob.Status.PROCESSING:
        return {
            "status": "processing",
            "message": "简历正在解析中，请稍等片刻。",
        }

    existing_profile_obj = UserProfile.objects.filter(user_id=user_id).first()
    existing_data = (existing_profile_obj.profile_data or {}) if existing_profile_obj else {}

    if job.status == ResumeParseJob.Status.COMPLETED and job.extracted_profile:
        return _apply_diff_with_interrupt(
            user_id, existing_data, job.extracted_profile,
            job.extraction_confidence,
        )

    # --- 执行解析 ---
    job.status = ResumeParseJob.Status.PROCESSING
    job.error_message = ""
    job.save(update_fields=["status", "error_message", "updated_at"])

    try:
        from chat_api.views import (
            _extract_resume_text,
            _field_confidence_from_profile,
            _llm_profile_extract,
            _missing_fields,
            _normalize_profile,
        )

        file_path = Path(settings.MEDIA_ROOT) / "user_uploads" / job.stored_filename
        text = _extract_resume_text(file_path)

        llm_result = _llm_profile_extract(text)
        if not llm_result:
            job.status = ResumeParseJob.Status.FAILED
            job.error_message = "LLM 解析失败或超时。"
            job.extraction_method = "llm"
            job.save(update_fields=["status", "error_message", "extraction_method", "updated_at"])
            return {"status": "failed", "message": "简历解析失败，请稍后重试。"}

        profile, confidence, field_confidence = llm_result
        if not field_confidence:
            field_confidence = _field_confidence_from_profile(profile)
        profile = _normalize_profile(profile)
        missing = _missing_fields(profile)

        job.extracted_profile = profile
        job.field_confidence = field_confidence
        job.missing_fields = missing
        job.extraction_confidence = confidence
        job.extraction_method = "llm"
        job.status = ResumeParseJob.Status.COMPLETED
        job.save(
            update_fields=[
                "extracted_profile", "field_confidence", "missing_fields",
                "extraction_confidence", "extraction_method", "status", "updated_at",
            ],
        )

        logger.info(
            "parse_resume: user_id=%s 解析完成 confidence=%.2f",
            user_id, confidence,
        )

        return _apply_diff_with_interrupt(
            user_id, existing_data, profile, confidence,
        )

    except Exception as exc:
        err_msg = str(exc)
        job.status = ResumeParseJob.Status.FAILED
        job.error_message = err_msg
        job.save(update_fields=["status", "error_message", "updated_at"])
        logger.exception("parse_resume: user_id=%s 解析异常", user_id)
        return {"status": "failed", "message": f"简历解析出错: {err_msg}"}
