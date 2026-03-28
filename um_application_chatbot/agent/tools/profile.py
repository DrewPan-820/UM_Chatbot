"""
agent.tools.profile
~~~~~~~~~~~~~~~~~~~~

用户画像工具：读取和更新当前用户的画像信息。
通过 RunnableConfig 注入 user_id，LLM 无需知道具体用户身份。

画像 Schema 固定，工具内置字段规范化：
- 语言成绩统一写入 language_tests 数组
- 冲突检测 + LangGraph interrupt() 实现标准 Human-in-the-Loop
"""

from __future__ import annotations

import copy
import logging
from typing import Any

from langchain_core.runnables import RunnableConfig
from langchain_core.tools import tool
from langgraph.types import interrupt

logger = logging.getLogger(__name__)

# ---- 画像 Schema 定义 ----
# 顶层平坦字段（字符串/数字）
FLAT_FIELDS = {
    "full_name", "email", "phone",
    "current_degree_level", "school", "major", "graduation_year",
    "gpa", "gpa_scale",
    "target_program", "target_degree", "nationality", "budget",
}
# 数组字段
ARRAY_FIELDS = {"education_history", "work_experience", "language_tests"}
# 语言成绩别名 → 标准 test_type 名称
LANGUAGE_ALIASES: dict[str, str] = {
    "ielts": "IELTS",
    "toefl": "TOEFL",
    "tofel": "TOEFL",
    "pte": "PTE",
    "duolingo": "Duolingo",
    "gre": "GRE",
    "gmat": "GMAT",
    "muet": "MUET",
}
INTERNAL_KEYS = {"has_profile", "_updated_at"}


def _normalize_fields(fields: dict[str, Any]) -> dict[str, Any]:
    """将 Agent 传入的字段规范化到画像 Schema。

    主要处理：
    - ielts/toefl/pte 等别名 → language_tests 数组条目
    - 未知字段放入 extra_info（不丢弃，但不污染顶层）
    """
    normalized: dict[str, Any] = {}
    lang_updates: list[dict[str, Any]] = []

    for key, value in fields.items():
        lower_key = key.lower().strip()

        if lower_key in LANGUAGE_ALIASES:
            lang_updates.append({
                "test_type": LANGUAGE_ALIASES[lower_key],
                "score": value,
            })
        elif key in FLAT_FIELDS:
            normalized[key] = value
        elif key in ARRAY_FIELDS:
            normalized[key] = value
        elif key in INTERNAL_KEYS:
            pass
        else:
            normalized[key] = value

    if lang_updates:
        normalized["_language_updates"] = lang_updates

    return normalized


def _apply_language_updates(
    existing: dict[str, Any],
    lang_updates: list[dict[str, Any]],
) -> tuple[dict[str, dict], dict[str, Any], list[dict[str, Any]]]:
    """将语言成绩更新合并到 language_tests 数组。

    Returns:
        (conflicts, applied, merged_tests)
    """
    tests = list(existing.get("language_tests") or [])
    conflicts = {}
    applied = {}

    for update in lang_updates:
        test_type = update["test_type"]
        new_score = update["score"]
        display_key = f"{test_type} 成绩"

        found = False
        for entry in tests:
            if (entry.get("test_type") or "").upper() == test_type.upper():
                found = True
                old_score = entry.get("score")
                if old_score is not None and str(old_score).strip() != str(new_score).strip():
                    conflicts[display_key] = {
                        "current": old_score,
                        "new": new_score,
                        "_test_type": test_type,
                    }
                else:
                    entry["score"] = new_score
                    applied[display_key] = new_score
                break

        if not found:
            tests.append({"test_type": test_type, "score": new_score})
            applied[display_key] = new_score

    return conflicts, applied, tests


def _get_user_id(config: RunnableConfig) -> int | None:
    return (config.get("configurable") or {}).get("user_id")


@tool
def get_user_profile(config: RunnableConfig) -> dict[str, Any]:
    """获取当前用户的画像信息（学历、GPA、语言成绩、目标院校等）。

    适用场景：
    - 需要根据用户背景给出个性化的申请建议
    - 判断用户是否满足某个项目的录取要求
    - 检查用户画像是否有缺失字段需要补充

    Returns:
        用户画像字典。若用户未建立画像，返回空 dict 并附带提示。
    """
    from chat_api.models import UserProfile

    user_id = _get_user_id(config)
    if not user_id:
        return {"error": "未获取到用户身份，无法查询画像。"}

    profile = UserProfile.objects.filter(user_id=user_id).first()
    if not profile or not profile.profile_data:
        logger.info("get_user_profile: user_id=%s 暂无画像", user_id)
        return {
            "has_profile": False,
            "message": "该用户暂未建立画像。可建议用户上传简历，或在对话中补充个人信息。",
        }

    data = profile.profile_data.copy()
    data["has_profile"] = True
    data["_updated_at"] = str(profile.updated_at)
    logger.info("get_user_profile: user_id=%s 返回画像 (%d 字段)", user_id, len(data))
    return data


@tool
def update_user_profile(fields: dict[str, Any], config: RunnableConfig) -> dict[str, Any]:
    """更新当前用户画像的指定字段（增量合并，不会覆盖未传入的字段）。

    内置冲突检测：如果新值与画像中的已有值不同，会自动暂停执行，
    弹出前端确认卡片让用户选择保留哪个值。无冲突的字段直接保存。

    **画像字段规范**（严格按此格式传入）：

    平坦字段：
    - full_name: 姓名
    - email: 邮箱
    - phone: 手机号
    - current_degree_level: 当前学历（如 "本科"、"硕士"）
    - school: 毕业院校
    - major: 专业
    - graduation_year: 毕业年份
    - gpa: GPA 数值
    - gpa_scale: GPA 满分制（如 "4.0"、"5.0"）
    - target_program: 目标项目（如 "Master of AI"）
    - target_degree: 目标学位（如 "硕士"、"博士"）
    - nationality: 国籍
    - budget: 预算

    语言成绩（直接用别名，系统自动归入 language_tests 数组）：
    - ielts: 雅思总分 → 例: {"ielts": 6.5}
    - toefl: 托福总分 → 例: {"toefl": 90}
    - pte / duolingo / gre / gmat / muet: 同理

    示例调用：
    - 用户说"我 GPA 3.5" → fields={"gpa": 3.5}
    - 用户说"我雅思 6.5" → fields={"ielts": 6.5}
    - 用户说"托福 100，GPA 3.8" → fields={"toefl": 100, "gpa": 3.8}

    Args:
        fields: 要更新的字段字典。仅传入需要更新的字段。

    Returns:
        更新后的完整画像。
    """
    from chat_api.models import ProfileVersion, UserProfile

    user_id = _get_user_id(config)
    if not user_id:
        return {"error": "未获取到用户身份，无法更新画像。"}

    if not fields:
        return {"error": "未提供需要更新的字段。"}

    normalized = _normalize_fields(fields)
    lang_updates = normalized.pop("_language_updates", None)

    profile_obj, created = UserProfile.objects.get_or_create(
        user_id=user_id,
        defaults={"profile_data": {}, "source": "agent_chat"},
    )
    existing = profile_obj.profile_data.copy() if profile_obj.profile_data else {}
    original_snapshot = copy.deepcopy(existing)

    # ---- 平坦字段冲突检测 ----
    flat_conflicts = {}
    flat_no_conflict = {}
    for key, new_val in normalized.items():
        old_val = existing.get(key)
        if old_val is not None and str(old_val).strip() != str(new_val).strip():
            flat_conflicts[key] = {"current": old_val, "new": new_val}
        else:
            flat_no_conflict[key] = new_val

    # ---- 语言成绩冲突检测 ----
    lang_conflicts = {}
    updated_tests = None
    if lang_updates:
        lang_conflicts, lang_applied, updated_tests = _apply_language_updates(existing, lang_updates)

    all_conflicts = {**flat_conflicts, **lang_conflicts}
    all_auto_applied = {**flat_no_conflict}
    if lang_updates and not lang_conflicts:
        all_auto_applied["language_tests"] = "已更新"

    final_flat = dict(flat_no_conflict)

    if all_conflicts:
        logger.info(
            "update_user_profile: user_id=%s 检测到 %d 个冲突字段 %s → interrupt",
            user_id, len(all_conflicts), list(all_conflicts.keys()),
        )
        user_choice = interrupt({
            "type": "profile_conflict",
            "conflicts": all_conflicts,
            "auto_applied": all_auto_applied,
        })
        if isinstance(user_choice, dict):
            for key, chosen_val in user_choice.items():
                conflict = all_conflicts.get(key)
                if not conflict:
                    continue
                if "_test_type" in conflict:
                    test_type = conflict["_test_type"]
                    tests = list(existing.get("language_tests") or [])
                    found = False
                    for entry in tests:
                        if (entry.get("test_type") or "").upper() == test_type.upper():
                            entry["score"] = chosen_val
                            found = True
                            break
                    if not found:
                        tests.append({"test_type": test_type, "score": chosen_val})
                    updated_tests = tests
                else:
                    final_flat[key] = chosen_val

    merged = existing.copy()
    merged.update(final_flat)
    if updated_tests is not None:
        merged["language_tests"] = updated_tests

    if merged == original_snapshot:
        return {"message": "无需更新（所有字段值相同或已由用户确认保留原值）。", "profile": existing}

    profile_obj.profile_data = merged
    profile_obj.source = "agent_chat"
    profile_obj.save(update_fields=["profile_data", "source", "updated_at"])

    ProfileVersion.objects.create(
        user_id=user_id,
        profile_data=merged,
        source="agent_chat",
    )

    changed_keys = [k for k in final_flat] + (["language_tests"] if updated_tests is not None else [])
    logger.info(
        "update_user_profile: user_id=%s 更新 %d 个字段 %s",
        user_id, len(changed_keys), changed_keys,
    )
    return {
        "message": f"已更新 {len(changed_keys)} 个字段: {', '.join(changed_keys)}",
        "updated_fields": changed_keys,
        "profile": merged,
    }
