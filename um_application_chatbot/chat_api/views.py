"""
chat_api.views
~~~~~~~~~~~~~~

面向前端的 REST API 端点：
    - POST /api/chat    —— SSE 流式聊天（实时推送思考过程 + 回答）
    - POST /api/upload  —— 上传文档文件，自动切分并写入向量数据库
    - GET  /api/health  —— 健康检查
"""

from __future__ import annotations

import json
import logging
import re
import hashlib
import time
import uuid
from concurrent.futures import ThreadPoolExecutor, TimeoutError as FuturesTimeoutError
from datetime import datetime
from pathlib import Path
from typing import Any, Generator

from django.conf import settings
from django.contrib.auth import authenticate, get_user_model
from django.http import StreamingHttpResponse
from langchain_core.prompts import ChatPromptTemplate
from langchain_openai import ChatOpenAI
from pydantic import BaseModel, ConfigDict, Field
from rest_framework import status
from rest_framework.authtoken.models import Token
from rest_framework.parsers import FormParser, MultiPartParser
from rest_framework.permissions import IsAuthenticated
from rest_framework.request import Request
from rest_framework.response import Response
from rest_framework.views import APIView

from chat_api.serializers import (
    ChatQuerySerializer,
    ChatResumeSerializer,
    FileUploadResponseSerializer,
    LoginSerializer,
    ProfileConfirmSerializer,
    ProfileUpdateSerializer,
    RegisterSerializer,
)
from chat_api.models import KnowledgeDocument, KnowledgeParentChunk, ProfileVersion, ResumeParseJob, UserProfile
from rag_engine.data_pipeline.loaders import load_pdf
from rag_engine.data_pipeline.splitters import split_documents, split_documents_with_parents
from rag_engine.data_pipeline.tagger import tag_chunks
from rag_engine.vector_store.retriever import VectorRetriever
from rag_engine.config import get_config, RAGConfig
from pypdf import PdfReader

logger: logging.Logger = logging.getLogger(__name__)
User = get_user_model()


# ===========================================================================
# SSE 辅助
# ===========================================================================

def _format_sse(event_type: str, data: dict) -> str:
    """将事件类型和数据格式化为 SSE 文本行。"""
    payload = json.dumps(data, ensure_ascii=False, default=str)
    return f"event: {event_type}\ndata: {payload}\n\n"


def _get_role(request: Request) -> str:
    """从请求头中提取当前调用角色。"""
    user = getattr(request, "user", None)
    if user and getattr(user, "is_authenticated", False):
        return "admin" if user.is_staff else "user"
    return (request.headers.get("X-User-Role") or "user").strip().lower()


def _extract_resume_text(file_path: Path) -> str:
    """提取简历文本（当前支持 PDF）。"""
    if file_path.suffix.lower() != ".pdf":
        raise ValueError("当前仅支持 PDF 自动解析，请上传 PDF 简历。")

    reader = PdfReader(str(file_path))
    text_parts: list[str] = []
    for page in reader.pages:
        text_parts.append(page.extract_text() or "")
    return "\n".join(text_parts).strip()


def _simple_profile_extract(text: str) -> dict[str, Any]:
    """简历文本的轻量结构化提取（规则版，后续可替换为 LLM/OCR skill）。"""
    email_match = re.search(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}", text)
    phone_match = re.search(r"(?:\+?\d[\d -]{8,}\d)", text)
    gpa_match = re.search(r"\bGPA[:\s]*([0-4]\.\d{1,2})\b", text, flags=re.IGNORECASE)
    gpa_scale_match = re.search(r"\b(?:out of|/)\s*(4\.0|5\.0|100)\b", text, flags=re.IGNORECASE)
    grad_year_match = re.search(r"\b(20\d{2})\b", text)
    ielts_match = re.search(r"\bIELTS[:\s]*([0-9](?:\.\d)?)\b", text, flags=re.IGNORECASE)
    toefl_match = re.search(r"\bTOEFL[:\s]*([0-9]{2,3})\b", text, flags=re.IGNORECASE)
    pte_match = re.search(r"\bPTE[:\s]*([0-9]{2,3})\b", text, flags=re.IGNORECASE)
    gre_match = re.search(r"\bGRE[:\s]*([0-9]{2,3})\b", text, flags=re.IGNORECASE)
    gmat_match = re.search(r"\bGMAT[:\s]*([0-9]{2,3})\b", text, flags=re.IGNORECASE)
    degree = ""
    if re.search(r"\b(master|msc|ms|ma)\b", text, flags=re.IGNORECASE):
        degree = "master"
    elif re.search(r"\b(bachelor|bsc|bs|ba)\b", text, flags=re.IGNORECASE):
        degree = "bachelor"

    language_tests: list[dict[str, Any]] = []
    if ielts_match:
        language_tests.append({"test_type": "IELTS", "score": float(ielts_match.group(1)), "test_date": ""})
    if toefl_match:
        language_tests.append({"test_type": "TOEFL", "score": int(toefl_match.group(1)), "test_date": ""})
    if pte_match:
        language_tests.append({"test_type": "PTE", "score": int(pte_match.group(1)), "test_date": ""})
    if gre_match:
        language_tests.append({"test_type": "GRE", "score": int(gre_match.group(1)), "test_date": ""})
    if gmat_match:
        language_tests.append({"test_type": "GMAT", "score": int(gmat_match.group(1)), "test_date": ""})

    profile = {
        "full_name": "",
        "email": email_match.group(0) if email_match else "",
        "phone": phone_match.group(0) if phone_match else "",
        "education_level": degree,
        "current_degree_level": degree,
        "school": "",
        "major": "",
        "graduation_year": grad_year_match.group(1) if grad_year_match else "",
        "gpa": float(gpa_match.group(1)) if gpa_match else None,
        "gpa_scale": gpa_scale_match.group(1) if gpa_scale_match else "",
        "ielts": float(ielts_match.group(1)) if ielts_match else None,
        "toefl": int(toefl_match.group(1)) if toefl_match else None,
        "pte": int(pte_match.group(1)) if pte_match else None,
        "gre": int(gre_match.group(1)) if gre_match else None,
        "gmat": int(gmat_match.group(1)) if gmat_match else None,
        "education_history": [
            {
                "degree_level": degree,
                "school": "",
                "major": "",
                "start_year": "",
                "end_year": grad_year_match.group(1) if grad_year_match else "",
                "gpa": float(gpa_match.group(1)) if gpa_match else None,
                "gpa_scale": gpa_scale_match.group(1) if gpa_scale_match else "",
            },
        ],
        "work_experience": [],
        "language_tests": language_tests,
        "work_experience_years": None,
        "research_experience": "",
        "project_keywords": [],
    }
    return profile


def _missing_fields(profile: dict[str, Any]) -> list[str]:
    required = settings.PROFILE_REQUIRED_FIELDS
    return [f for f in required if not profile.get(f)]


class ExtractedProfile(BaseModel):
    model_config = ConfigDict(extra="forbid")

    # 摘要字段（兼容当前链路）
    full_name: str = ""
    email: str = ""
    phone: str = ""
    education_level: str = ""
    current_degree_level: str = ""
    school: str = ""
    major: str = ""
    graduation_year: str = ""
    gpa: float | None = None
    gpa_scale: str = ""
    ielts: float | None = None
    toefl: int | None = None
    pte: int | None = None
    gre: int | None = None
    gmat: int | None = None
    # 多段结构化字段（推荐主用）
    education_history: list[dict[str, Any]] = Field(default_factory=list)
    work_experience: list[dict[str, Any]] = Field(default_factory=list)
    language_tests: list[dict[str, Any]] = Field(default_factory=list)
    work_experience_years: float | None = None
    research_experience: str = ""
    project_keywords: list[str] = Field(default_factory=list)
    field_confidence: dict[str, float] = Field(default_factory=dict)
    confidence: float = Field(default=0.6, ge=0.0, le=1.0)


def _llm_profile_extract(text: str) -> tuple[dict[str, Any], float, dict[str, float]] | None:
    """使用 LLM 抽取画像字段，失败时返回 None。"""
    config = get_config()
    if not config.openai_api_key:
        return None

    llm = ChatOpenAI(
        model=config.llm_model_name,
        openai_api_key=config.openai_api_key,
        openai_api_base=config.openai_base_url,
        temperature=0,
    )
    prompt = ChatPromptTemplate.from_messages([
        (
            "system",
            "你是留学申请简历信息提取助手。请严格从简历原文提取字段，缺失留空，不要臆造。"
            "输出字段必须包含：full_name,email,phone,education_level,current_degree_level,"
            "school,major,graduation_year,gpa,gpa_scale,ielts,toefl,pte,gre,gmat,"
            "education_history,work_experience,language_tests,"
            "work_experience_years,research_experience,project_keywords,"
            "field_confidence,confidence。",
        ),
        (
            "human",
            "请从以下简历文本中提取字段并给出整体置信度（0-1）：\n\n{text}",
        ),
    ])
    chain = prompt | llm.with_structured_output(ExtractedProfile)
    timeout_seconds = max(1, int(settings.PROFILE_PARSE_TIMEOUT_SECONDS))
    with ThreadPoolExecutor(max_workers=1) as executor:
        try:
            future = executor.submit(chain.invoke, {"text": text[:12000]})
        except RuntimeError as exc:
            logger.warning("LLM 简历解析任务提交失败: %s", exc)
            return None
        try:
            result = future.result(timeout=timeout_seconds)
        except FuturesTimeoutError:
            logger.warning("LLM 简历解析超时（%ss）", timeout_seconds)
            return None
    profile = result.model_dump()
    confidence = float(profile.pop("confidence", 0.6))
    field_confidence = profile.pop("field_confidence", {}) or {}
    return profile, confidence, field_confidence


_LANG_FLAT_TO_TEST_TYPE = {
    "ielts": "IELTS",
    "toefl": "TOEFL",
    "pte": "PTE",
    "gre": "GRE",
    "gmat": "GMAT",
    "duolingo": "Duolingo",
    "muet": "MUET",
}


def _normalize_profile(profile: dict[str, Any]) -> dict[str, Any]:
    """将 LLM 提取结果归一化到标准画像 Schema。

    核心逻辑：
    1. education_history → 回填 school/major 等摘要字段
    2. 平坦语言字段 (ielts/toefl/…) → 收拢到 language_tests 数组，然后删除
    """
    profile.setdefault("education_history", [])
    profile.setdefault("work_experience", [])
    profile.setdefault("language_tests", [])

    # ---- 回填 education 摘要 ----
    edu = None
    if isinstance(profile["education_history"], list) and profile["education_history"]:
        edu = profile["education_history"][-1]
    if isinstance(edu, dict):
        profile["education_level"] = profile.get("education_level") or edu.get("degree_level", "")
        profile["current_degree_level"] = profile.get("current_degree_level") or edu.get("degree_level", "")
        profile["school"] = profile.get("school") or edu.get("school", "")
        profile["major"] = profile.get("major") or edu.get("major", "")
        profile["graduation_year"] = profile.get("graduation_year") or edu.get("end_year", "")
        profile["gpa"] = profile.get("gpa") if profile.get("gpa") is not None else edu.get("gpa")
        profile["gpa_scale"] = profile.get("gpa_scale") or edu.get("gpa_scale", "")

    # ---- 收拢平坦语言字段到 language_tests ----
    tests = list(profile.get("language_tests") or [])
    existing_types = {
        str(t.get("test_type", "")).upper()
        for t in tests if isinstance(t, dict)
    }

    for flat_key, test_type in _LANG_FLAT_TO_TEST_TYPE.items():
        score = profile.get(flat_key)
        if score is None:
            continue
        if test_type.upper() not in existing_types:
            tests.append({"test_type": test_type, "score": score})
        profile.pop(flat_key, None)

    profile["language_tests"] = tests

    # ---- 清理非 Schema 字段 ----
    profile.pop("education_level", None)

    return profile


def _field_confidence_from_profile(profile: dict[str, Any]) -> dict[str, float]:
    """根据字段是否命中生成置信度（规则版）。"""
    conf: dict[str, float] = {}
    for key, value in profile.items():
        conf[key] = 0.85 if value not in ("", None) else 0.2
    return conf


def _missing_field_questions(missing_fields: list[str]) -> list[str]:
    # 简历上传阶段不主动追问申请意图类问题（后续由聊天 Agent 决策补问）
    templates = {
        "education_level": "你当前/最高学历是什么？（本科/硕士等）",
        "school": "你的毕业院校是？",
        "major": "你的专业背景是什么？",
        "gpa": "请补充你的 GPA 分数。",
        "gpa_scale": "你的 GPA 是几分制？（如 4.0 / 5.0 / 100）",
    }
    return [templates[f] for f in missing_fields if f in templates]


def _low_confidence_fields(field_confidence: dict[str, float]) -> list[str]:
    threshold = settings.PROFILE_LOW_CONFIDENCE_THRESHOLD
    return [k for k, v in field_confidence.items() if float(v) < threshold]


# ===========================================================================
# 健康检查
# ===========================================================================

class HealthView(APIView):
    """轻量健康检查端点，仅用于前端检测后端是否在线。"""

    def get(self, request: Request) -> Response:
        return Response({"status": "ok"}, status=status.HTTP_200_OK)


class RegisterView(APIView):
    """用户注册。"""

    def post(self, request: Request) -> Response:
        serializer = RegisterSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        data = serializer.validated_data

        username = data["username"].strip()
        password = data["password"]
        role = data.get("role", "user")
        invite_code = data.get("admin_invite_code", "")

        if User.objects.filter(username=username).exists():
            return Response({"error": "用户名已存在。"}, status=status.HTTP_400_BAD_REQUEST)

        is_staff = False
        if role == "admin":
            expected_code = (settings.ADMIN_INVITE_CODE or "").strip()
            if not expected_code or invite_code != expected_code:
                return Response(
                    {"error": "管理员邀请码无效。"},
                    status=status.HTTP_403_FORBIDDEN,
                )
            is_staff = True

        user = User.objects.create_user(
            username=username,
            password=password,
            is_staff=is_staff,
        )
        token, _ = Token.objects.get_or_create(user=user)
        return Response(
            {
                "token": token.key,
                "user": {
                    "username": user.username,
                    "role": "admin" if user.is_staff else "user",
                },
            },
            status=status.HTTP_201_CREATED,
        )


class LoginView(APIView):
    """用户登录。"""

    def post(self, request: Request) -> Response:
        serializer = LoginSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        username = serializer.validated_data["username"]
        password = serializer.validated_data["password"]

        user = authenticate(request=request, username=username, password=password)
        if not user:
            return Response({"error": "用户名或密码错误。"}, status=status.HTTP_401_UNAUTHORIZED)

        token, _ = Token.objects.get_or_create(user=user)
        return Response(
            {
                "token": token.key,
                "user": {
                    "username": user.username,
                    "role": "admin" if user.is_staff else "user",
                },
            },
            status=status.HTTP_200_OK,
        )


class MeView(APIView):
    """获取当前登录用户信息。"""

    permission_classes = [IsAuthenticated]

    def get(self, request: Request) -> Response:
        user = request.user
        return Response(
            {
                "username": user.username,
                "role": "admin" if user.is_staff else "user",
            },
            status=status.HTTP_200_OK,
        )


class LogoutView(APIView):
    """退出登录（删除当前 token）。"""

    permission_classes = [IsAuthenticated]

    def post(self, request: Request) -> Response:
        Token.objects.filter(key=str(request.auth)).delete()
        return Response({"message": "已退出登录。"}, status=status.HTTP_200_OK)


# ===========================================================================
# 聊天（SSE 流式）
# ===========================================================================

class ChatView(APIView):
    """留学申请答疑聊天端点（SSE 流式输出 — Agent 版）。

    基于 LangGraph ReAct Agent，LLM 自主决策是否调用工具。

    **SSE 事件类型**::

        event: thought      → {"content": "Agent 思考过程"}
        event: tool_call    → {"tool": "search_knowledge_base", "args": {...}}
        event: tool_result  → {"tool": "search_knowledge_base", "result_preview": "..."}
        event: answer       → {"content": "最终回答文本"}
        event: meta         → {"sources": [...], "tools_used": [...], "session_id": "..."}
        event: done         → {}
        event: error        → {"message": "错误信息"}
    """

    permission_classes = [IsAuthenticated]

    def post(self, request: Request) -> StreamingHttpResponse | Response:
        """处理 POST 请求：执行 Agent 流式问答。"""
        request_id = getattr(request, "request_id", "-")
        serializer = ChatQuerySerializer(data=request.data)
        if not serializer.is_valid():
            logger.warning(
                "chat request invalid | request_id=%s errors=%s",
                request_id,
                serializer.errors,
            )
            return Response(
                {"errors": serializer.errors},
                status=status.HTTP_400_BAD_REQUEST,
            )

        validated: dict[str, Any] = serializer.validated_data
        question: str = validated["question"]
        session_id: str = validated.get("session_id") or str(uuid.uuid4())

        logger.info(
            "chat request received | request_id=%s session_id=%s question_len=%d user=%s",
            request_id,
            session_id,
            len(question),
            request.user.username,
        )

        user_id: int = request.user.id

        def event_stream() -> Generator[str, None, None]:
            from chat_api.chat_history import save_assistant_message, save_user_message

            save_user_message(session_id, user_id, question)

            started = time.perf_counter()
            event_count = 0
            has_error = False
            answer_text = ""
            all_sources: list[dict] = []
            all_steps: list[dict] = []
            try:
                from agent.core import get_agent_runner

                runner = get_agent_runner()
                for event_type, data in runner.stream(
                    question=question,
                    user_id=user_id,
                    session_id=session_id,
                ):
                    if event_type == "heartbeat":
                        yield ": heartbeat\n\n"
                    else:
                        event_count += 1
                        if event_type == "answer":
                            answer_text = data.get("content", "")
                        elif event_type == "meta":
                            all_sources = data.get("sources", [])
                        elif event_type in ("thought", "tool_call", "tool_result"):
                            all_steps.append({"type": event_type, **data})
                        yield _format_sse(event_type, data)
            except Exception:
                has_error = True
                logger.exception("Agent 流式执行异常")
                yield _format_sse("error", {"message": "服务器内部错误，请稍后重试。"})
            finally:
                if answer_text and not has_error:
                    save_assistant_message(session_id, answer_text, all_steps, all_sources)
                retrieval_mode = "-"
                retrieval_elapsed_ms = -1
                if all_sources:
                    first_meta = (all_sources[0] or {}).get("metadata") or {}
                    retrieval_mode = first_meta.get("_retrieval_mode", "-")
                    retrieval_elapsed_ms = first_meta.get("_retrieval_elapsed_ms", -1)
                elapsed_ms = (time.perf_counter() - started) * 1000
                logger.info(
                    "chat stream finished | request_id=%s session_id=%s elapsed_ms=%.1f events=%d error=%s kb_hits=%d retrieval_mode=%s retrieval_ms=%s",
                    request_id,
                    session_id,
                    elapsed_ms,
                    event_count,
                    has_error,
                    len(all_sources),
                    retrieval_mode,
                    retrieval_elapsed_ms,
                )

        response = StreamingHttpResponse(
            event_stream(),
            content_type="text/event-stream",
        )
        response["Cache-Control"] = "no-cache"
        response["X-Accel-Buffering"] = "no"
        return response


# ===========================================================================
# Human-in-the-Loop：恢复被 interrupt 暂停的 Agent 图执行
# ===========================================================================

class ChatResumeView(APIView):
    """恢复因 Human-in-the-Loop 暂停的 Agent 图执行。

    前端在用户通过冲突确认卡片做出选择后，调用此端点将选择结果
    传回 Agent，图从 interrupt() 处恢复继续执行。

    响应格式与 ChatView 相同（SSE 流式）。
    """

    permission_classes = [IsAuthenticated]

    def post(self, request: Request) -> StreamingHttpResponse | Response:
        request_id = getattr(request, "request_id", "-")
        serializer = ChatResumeSerializer(data=request.data)
        if not serializer.is_valid():
            return Response(
                {"errors": serializer.errors},
                status=status.HTTP_400_BAD_REQUEST,
            )

        validated = serializer.validated_data
        session_id: str = validated["session_id"]
        user_choice: dict = validated["user_choice"]
        user_id: int = request.user.id

        logger.info(
            "chat resume received | request_id=%s session_id=%s user=%s choice_fields=%s",
            request_id,
            session_id,
            request.user.username,
            list(user_choice.keys()),
        )

        def event_stream() -> Generator[str, None, None]:
            from chat_api.chat_history import save_assistant_message

            started = time.perf_counter()
            event_count = 0
            has_error = False
            answer_text = ""
            all_sources: list[dict] = []
            all_steps: list[dict] = []
            try:
                from agent.core import get_agent_runner

                runner = get_agent_runner()
                for event_type, data in runner.resume(
                    user_choice=user_choice,
                    user_id=user_id,
                    session_id=session_id,
                ):
                    if event_type == "heartbeat":
                        yield ": heartbeat\n\n"
                    else:
                        event_count += 1
                        if event_type == "answer":
                            answer_text = data.get("content", "")
                        elif event_type == "meta":
                            all_sources = data.get("sources", [])
                        elif event_type in ("thought", "tool_call", "tool_result"):
                            all_steps.append({"type": event_type, **data})
                        yield _format_sse(event_type, data)
            except Exception:
                has_error = True
                logger.exception("Agent resume 流式执行异常")
                yield _format_sse("error", {"message": "服务器内部错误，请稍后重试。"})
            finally:
                if answer_text and not has_error:
                    save_assistant_message(session_id, answer_text, all_steps, all_sources)
                retrieval_mode = "-"
                retrieval_elapsed_ms = -1
                if all_sources:
                    first_meta = (all_sources[0] or {}).get("metadata") or {}
                    retrieval_mode = first_meta.get("_retrieval_mode", "-")
                    retrieval_elapsed_ms = first_meta.get("_retrieval_elapsed_ms", -1)
                elapsed_ms = (time.perf_counter() - started) * 1000
                logger.info(
                    "chat resume finished | request_id=%s session_id=%s elapsed_ms=%.1f events=%d error=%s kb_hits=%d retrieval_mode=%s retrieval_ms=%s",
                    request_id,
                    session_id,
                    elapsed_ms,
                    event_count,
                    has_error,
                    len(all_sources),
                    retrieval_mode,
                    retrieval_elapsed_ms,
                )

        response = StreamingHttpResponse(
            event_stream(),
            content_type="text/event-stream",
        )
        response["Cache-Control"] = "no-cache"
        response["X-Accel-Buffering"] = "no"
        return response


# ===========================================================================
# 聊天历史
# ===========================================================================

class ChatSessionsView(APIView):
    """获取当前用户的会话列表。"""

    permission_classes = [IsAuthenticated]

    def get(self, request: Request) -> Response:
        from chat_api.chat_history import list_sessions
        sessions = list_sessions(request.user.id)
        return Response({"sessions": sessions})


class ChatHistoryView(APIView):
    """获取指定会话的聊天历史。"""

    permission_classes = [IsAuthenticated]

    def get(self, request: Request, session_id: str) -> Response:
        from chat_api.chat_history import load_history
        from chat_api.models import ChatSession

        if not ChatSession.objects.filter(id=session_id, user=request.user).exists():
            return Response({"error": "会话不存在"}, status=status.HTTP_404_NOT_FOUND)

        messages = load_history(session_id)
        return Response({"session_id": session_id, "messages": messages})


class ChatHistoryManageView(APIView):
    """清空当前用户的所有聊天历史（短期记忆）。"""

    permission_classes = [IsAuthenticated]

    def delete(self, request: Request) -> Response:
        from chat_api.chat_history import clear_all_history

        session_count, message_count = clear_all_history(request.user.id)
        return Response(
            {
                "deleted_sessions": session_count,
                "deleted_messages": message_count,
                "message": "短期记忆已清空",
            }
        )


# ===========================================================================
# 长期记忆管理
# ===========================================================================

class MemoryView(APIView):
    """用户长期记忆管理。"""

    permission_classes = [IsAuthenticated]

    def get(self, request: Request) -> Response:
        """获取当前用户的记忆条数。"""
        from agent.memory_store import get_memory_store
        store = get_memory_store()
        count = store.count(request.user.id)
        return Response({"count": count})

    def delete(self, request: Request) -> Response:
        """删除当前用户的所有长期记忆。"""
        from agent.memory_store import get_memory_store
        store = get_memory_store()
        deleted = store.delete_all(request.user.id)
        return Response({"deleted": deleted, "message": "长期记忆已清空"})


# ===========================================================================
# 文档上传
# ===========================================================================


def _ingest_with_pipeline(
    *,
    documents: list[Any],
    doc_id: str,
    filename: str,
    uploader: str,
    preset_faculty: str,
    preset_programme: str,
    rag_config: RAGConfig,
) -> tuple[list[Any], list[Any]]:
    """统一的入库流水线：parent-child 分块 → 标签 → 向量化 → 存 parent。

    Returns:
        (children, parents)
    """
    if rag_config.parent_child_enabled:
        children, parents = split_documents_with_parents(
            documents, doc_id=doc_id, config=rag_config,
        )
    else:
        children = split_documents(documents, config=rag_config)
        parents = []

    FileUploadView._annotate_chunks(
        chunks=children,
        doc_id=doc_id,
        filename=filename,
        uploader=uploader,
    )

    if rag_config.tagging_enabled and children:
        children, _doc_tags = tag_chunks(
            children,
            config=rag_config,
            preset_faculty=preset_faculty,
            preset_programme=preset_programme,
        )
    elif preset_faculty or preset_programme:
        for c in children:
            c.metadata["faculty"] = preset_faculty
            c.metadata["programme"] = preset_programme

    retriever = VectorRetriever()
    try:
        retriever.ingest(children)
    finally:
        retriever.close()

    if parents:
        parent_objs = [
            KnowledgeParentChunk(
                parent_id=p.metadata["parent_id"],
                doc_id=doc_id,
                content=p.page_content,
                chunk_index=p.metadata.get("chunk_index", 0),
            )
            for p in parents
        ]
        KnowledgeParentChunk.objects.bulk_create(parent_objs, ignore_conflicts=True)

    return children, parents


class FileUploadView(APIView):
    """文档上传端点。

    支持上传 PDF 文件，自动完成 加载 → 切分 → 入库 流程。
    """

    parser_classes = [MultiPartParser, FormParser]
    ALLOWED_EXTENSIONS: set[str] = {".pdf"}
    permission_classes = [IsAuthenticated]

    _PDF_META_BLACKLIST = {
        "source", "page", "moddate", "creationdate", "creator", "producer",
        "author", "title", "subject", "keywords", "trapped",
        "modDate", "creationDate",
    }

    @staticmethod
    def _annotate_chunks(
        chunks: list[Any],
        doc_id: str,
        filename: str,
        uploader: str,
    ) -> None:
        for idx, chunk in enumerate(chunks):
            raw_meta = dict(getattr(chunk, "metadata", {}) or {})
            meta = {
                k: v for k, v in raw_meta.items()
                if k not in FileUploadView._PDF_META_BLACKLIST
            }
            meta["doc_id"] = doc_id
            meta["chunk_id"] = idx
            meta["filename"] = filename
            meta["uploaded_by"] = uploader
            chunk.metadata = meta

    def post(self, request: Request) -> Response:
        """处理 POST 请求：上传文档并写入向量数据库。"""
        if _get_role(request) != "admin":
            return Response(
                {"error": "仅管理员可执行知识库入库操作。"},
                status=status.HTTP_403_FORBIDDEN,
            )

        request_id = getattr(request, "request_id", "-")
        started = time.perf_counter()
        uploaded_file = request.FILES.get("file")

        if not uploaded_file:
            logger.warning("upload request missing file | request_id=%s", request_id)
            return Response(
                {"error": "请上传文件，字段名为 'file'。"},
                status=status.HTTP_400_BAD_REQUEST,
            )

        filename: str = uploaded_file.name
        suffix: str = Path(filename).suffix.lower()
        logger.info(
            "upload request received | request_id=%s filename=%s size_bytes=%s",
            request_id,
            filename,
            getattr(uploaded_file, "size", "unknown"),
        )
        if suffix not in self.ALLOWED_EXTENSIONS:
            logger.warning(
                "upload unsupported file type | request_id=%s filename=%s suffix=%s",
                request_id,
                filename,
                suffix,
            )
            return Response(
                {"error": f"不支持的文件类型: {suffix}，目前仅支持 {self.ALLOWED_EXTENSIONS}"},
                status=status.HTTP_400_BAD_REQUEST,
            )

        try:
            upload_dir = Path(settings.MEDIA_ROOT) / "knowledge_base"
            upload_dir.mkdir(parents=True, exist_ok=True)

            doc_id = str(uuid.uuid4())
            stored_name = f"{doc_id}{suffix}"
            stored_path = upload_dir / stored_name
            hasher = hashlib.sha256()
            with stored_path.open("wb") as target:
                for chunk in uploaded_file.chunks():
                    target.write(chunk)
                    hasher.update(chunk)
            file_hash = hasher.hexdigest()

            preset_faculty = request.data.get("faculty", "").strip()
            preset_programme = request.data.get("programme", "").strip()
            rag_config: RAGConfig = get_config()

            documents = load_pdf(stored_path)
            children, parents = _ingest_with_pipeline(
                documents=documents,
                doc_id=doc_id,
                filename=filename,
                uploader=request.user.username,
                preset_faculty=preset_faculty,
                preset_programme=preset_programme,
                rag_config=rag_config,
            )
            logger.info(
                "文件 '%s' 加载完成: %d 页 → %d children, %d parents",
                filename, len(documents), len(children), len(parents),
            )

            faculty_final = (children[0].metadata.get("faculty", "") if children else preset_faculty)
            programme_final = (children[0].metadata.get("programme", "") if children else preset_programme)

            kb_doc = KnowledgeDocument.objects.create(
                id=doc_id,
                uploader=request.user,
                filename=filename,
                file_hash=file_hash,
                stored_path=str(stored_path),
                chunk_count=len(children),
                vector_count=len(children),
                faculty=faculty_final,
                programme=programme_final,
                status=KnowledgeDocument.Status.ACTIVE,
            )

            response_data: dict[str, Any] = {
                "message": "文件上传并入库成功",
                "filename": filename,
                "chunk_count": len(children),
                "document_id": str(kb_doc.id),
            }
            out_serializer = FileUploadResponseSerializer(data=response_data)
            out_serializer.is_valid(raise_exception=True)
            logger.info(
                "upload completed | request_id=%s doc_id=%s filename=%s children=%d parents=%d elapsed_ms=%.1f",
                request_id,
                kb_doc.id,
                filename,
                len(children),
                len(parents),
                (time.perf_counter() - started) * 1000,
            )
            return Response(out_serializer.validated_data, status=status.HTTP_200_OK)

        except Exception:
            logger.exception(
                "文件上传处理异常 | request_id=%s filename=%s elapsed_ms=%.1f",
                request_id,
                filename,
                (time.perf_counter() - started) * 1000,
            )
            return Response(
                {"error": "文件处理失败，请检查文件格式后重试。"},
                status=status.HTTP_500_INTERNAL_SERVER_ERROR,
            )


class AdminKnowledgeDocumentsView(APIView):
    """管理员知识库文档台账查询。"""

    permission_classes = [IsAuthenticated]

    def get(self, request: Request) -> Response:
        if _get_role(request) != "admin":
            return Response({"error": "仅管理员可访问。"}, status=status.HTTP_403_FORBIDDEN)

        docs = (
            KnowledgeDocument.objects.select_related("uploader")
            .order_by("-updated_at")[:200]
        )
        data = [
            {
                "document_id": str(doc.id),
                "filename": doc.filename,
                "file_hash": doc.file_hash,
                "chunk_count": doc.chunk_count,
                "vector_count": doc.vector_count,
                "faculty": doc.faculty,
                "programme": doc.programme,
                "status": doc.status,
                "uploader": doc.uploader.username if doc.uploader else "",
                "created_at": doc.created_at,
                "updated_at": doc.updated_at,
            }
            for doc in docs
        ]
        return Response({"documents": data})


class AdminKnowledgeDocumentDetailView(APIView):
    """管理员删除/重建指定知识库文档。"""

    permission_classes = [IsAuthenticated]

    def delete(self, request: Request, doc_id: str) -> Response:
        if _get_role(request) != "admin":
            return Response({"error": "仅管理员可访问。"}, status=status.HTTP_403_FORBIDDEN)
        try:
            doc = KnowledgeDocument.objects.get(id=doc_id)
        except KnowledgeDocument.DoesNotExist:
            return Response({"error": "文档不存在。"}, status=status.HTTP_404_NOT_FOUND)

        doc_id_str = str(doc.id)
        retriever = VectorRetriever()
        try:
            deleted_vectors = retriever.delete_by_doc_id(doc_id_str)
        finally:
            retriever.close()

        KnowledgeParentChunk.objects.filter(doc_id=doc_id_str).delete()

        doc.status = KnowledgeDocument.Status.DELETED
        doc.vector_count = 0
        doc.save(update_fields=["status", "vector_count", "updated_at"])
        return Response(
            {
                "document_id": str(doc.id),
                "deleted_vectors": deleted_vectors,
                "message": "文档已删除并从知识库移除",
            }
        )

    def post(self, request: Request, doc_id: str) -> Response:
        """重建指定文档向量（路径: /api/admin/kb/documents/{doc_id}/rebuild）。"""
        if not request.path.endswith("/rebuild"):
            return Response({"error": "不支持的操作。"}, status=status.HTTP_405_METHOD_NOT_ALLOWED)
        if _get_role(request) != "admin":
            return Response({"error": "仅管理员可访问。"}, status=status.HTTP_403_FORBIDDEN)
        try:
            doc = KnowledgeDocument.objects.get(id=doc_id)
        except KnowledgeDocument.DoesNotExist:
            return Response({"error": "文档不存在。"}, status=status.HTTP_404_NOT_FOUND)

        stored_path = Path(doc.stored_path)
        if not stored_path.exists():
            return Response({"error": "文档文件不存在，无法重建。"}, status=status.HTTP_400_BAD_REQUEST)

        rag_config: RAGConfig = get_config()
        doc_id_str = str(doc.id)

        retriever = VectorRetriever()
        try:
            retriever.delete_by_doc_id(doc_id_str)
        finally:
            retriever.close()

        KnowledgeParentChunk.objects.filter(doc_id=doc_id_str).delete()

        documents = load_pdf(stored_path)
        children, parents = _ingest_with_pipeline(
            documents=documents,
            doc_id=doc_id_str,
            filename=doc.filename,
            uploader=request.user.username,
            preset_faculty=doc.faculty,
            preset_programme=doc.programme,
            rag_config=rag_config,
        )

        faculty_final = (children[0].metadata.get("faculty", "") if children else doc.faculty)
        programme_final = (children[0].metadata.get("programme", "") if children else doc.programme)

        doc.status = KnowledgeDocument.Status.ACTIVE
        doc.chunk_count = len(children)
        doc.vector_count = len(children)
        doc.faculty = faculty_final
        doc.programme = programme_final
        doc.save(update_fields=["status", "chunk_count", "vector_count", "faculty", "programme", "updated_at"])
        return Response(
            {
                "document_id": doc_id_str,
                "chunk_count": len(children),
                "message": "文档重建成功",
            }
        )


class ProfileUploadView(APIView):
    """用户个人文件上传端点（用于后续 OCR 与画像构建）。"""

    parser_classes = [MultiPartParser, FormParser]
    ALLOWED_EXTENSIONS: set[str] = {".pdf", ".doc", ".docx", ".png", ".jpg", ".jpeg"}
    permission_classes = [IsAuthenticated]

    def post(self, request: Request) -> Response:
        request_id = getattr(request, "request_id", "-")
        started = time.perf_counter()
        uploaded_file = request.FILES.get("file")

        if not uploaded_file:
            return Response(
                {"error": "请上传文件，字段名为 'file'。"},
                status=status.HTTP_400_BAD_REQUEST,
            )

        filename = uploaded_file.name
        suffix = Path(filename).suffix.lower()
        if suffix not in self.ALLOWED_EXTENSIONS:
            return Response(
                {"error": f"不支持的文件类型: {suffix}"},
                status=status.HTTP_400_BAD_REQUEST,
            )

        try:
            upload_dir = Path(settings.MEDIA_ROOT) / "user_uploads"
            upload_dir.mkdir(parents=True, exist_ok=True)

            # 上传新简历时，清理该用户旧的解析任务和文件（画像保留，交由 diff 合并）
            old_jobs = list(ResumeParseJob.objects.filter(user=request.user))
            old_filenames = [j.stored_filename for j in old_jobs if j.stored_filename]
            ResumeParseJob.objects.filter(user=request.user).delete()
            for old_name in old_filenames:
                old_path = upload_dir / old_name
                if old_path.exists() and old_path.is_file():
                    old_path.unlink(missing_ok=True)

            file_id = str(uuid.uuid4())
            ts = datetime.now().strftime("%Y%m%d%H%M%S")
            safe_name = f"{file_id}_{ts}{suffix}"
            target_path = upload_dir / safe_name

            with target_path.open("wb") as f:
                for chunk in uploaded_file.chunks():
                    f.write(chunk)

            logger.info(
                "profile upload completed | request_id=%s filename=%s stored_as=%s size_bytes=%s elapsed_ms=%.1f",
                request_id,
                filename,
                safe_name,
                getattr(uploaded_file, "size", "unknown"),
                (time.perf_counter() - started) * 1000,
            )

            job = ResumeParseJob.objects.create(
                user=request.user,
                original_filename=filename,
                stored_filename=safe_name,
                status=ResumeParseJob.Status.UPLOADED,
            )

            return Response(
                {
                    "message": "用户文件上传成功",
                    "file_id": file_id,
                    "job_id": str(job.id),
                    "filename": filename,
                    "stored_filename": safe_name,
                },
                status=status.HTTP_200_OK,
            )
        except Exception:
            logger.exception("profile upload failed | request_id=%s filename=%s", request_id, filename)
            return Response(
                {"error": "用户文件上传失败，请稍后重试。"},
                status=status.HTTP_500_INTERNAL_SERVER_ERROR,
            )


class ProfileParseView(APIView):
    """触发用户文件解析，返回画像草稿。"""

    permission_classes = [IsAuthenticated]

    def post(self, request: Request, job_id: str) -> Response:
        force_reparse = str(request.query_params.get("force", "0")).lower() in ("1", "true", "yes")
        try:
            job = ResumeParseJob.objects.get(id=job_id, user=request.user)
        except ResumeParseJob.DoesNotExist:
            return Response({"error": "解析任务不存在。"}, status=status.HTTP_404_NOT_FOUND)

        if job.status == ResumeParseJob.Status.PROCESSING and not force_reparse:
            return Response(
                {
                    "job_id": str(job.id),
                    "status": job.status,
                    "message": "解析进行中，请稍后重试。",
                },
                status=status.HTTP_202_ACCEPTED,
            )

        if job.status == ResumeParseJob.Status.COMPLETED and not force_reparse:
            return Response(
                {
                    "job_id": str(job.id),
                    "status": job.status,
                    "profile": job.extracted_profile,
                    "field_confidence": job.field_confidence,
                    "missing_fields": job.missing_fields,
                    "low_confidence_fields": _low_confidence_fields(job.field_confidence),
                    "follow_up_questions": _missing_field_questions(
                        [],
                    ),
                    "needs_user_input": False,
                    "auto_saved": True,
                    "required_fields": settings.PROFILE_REQUIRED_FIELDS,
                    "low_confidence_threshold": settings.PROFILE_LOW_CONFIDENCE_THRESHOLD,
                },
                status=status.HTTP_200_OK,
            )

        job.status = ResumeParseJob.Status.PROCESSING
        job.error_message = ""
        job.save(update_fields=["status", "error_message", "updated_at"])

        try:
            file_path = Path(settings.MEDIA_ROOT) / "user_uploads" / job.stored_filename
            text = _extract_resume_text(file_path)
            llm_result = _llm_profile_extract(text)
            if not llm_result:
                job.status = ResumeParseJob.Status.FAILED
                job.error_message = "LLM 解析失败或超时，请稍后重试。"
                job.extraction_method = "llm"
                job.save(update_fields=["status", "error_message", "extraction_method", "updated_at"])
                return Response(
                    {"error": "LLM 解析失败或超时，请稍后重试。"},
                    status=status.HTTP_422_UNPROCESSABLE_ENTITY,
                )

            profile, confidence, field_confidence = llm_result
            method = "llm"
            if not field_confidence:
                field_confidence = _field_confidence_from_profile(profile)
            profile = _normalize_profile(profile)
            missing = _missing_fields(profile)
            low_conf_fields = _low_confidence_fields(field_confidence)
            # 简历上传阶段不强制用户补充，后续由聊天 Agent 按需追问
            needs_user_input = False
            job.extracted_profile = profile
            job.field_confidence = field_confidence
            job.missing_fields = missing
            job.extraction_confidence = confidence
            job.extraction_method = method
            job.status = (
                ResumeParseJob.Status.NEEDS_CONFIRMATION
                if needs_user_input
                else ResumeParseJob.Status.COMPLETED
            )
            job.save(
                update_fields=[
                    "extracted_profile",
                    "field_confidence",
                    "missing_fields",
                    "extraction_confidence",
                    "extraction_method",
                    "status",
                    "updated_at",
                ],
            )

            # diff 合并：新字段自动追加，冲突字段交给前端 UI 确认
            existing_obj = UserProfile.objects.filter(user=request.user).first()
            existing_data = (existing_obj.profile_data or {}) if existing_obj else {}

            from agent.tools.resume import _diff_profiles
            diff = _diff_profiles(existing_data, profile)

            if diff["auto_applied"]:
                merged = existing_data.copy()
                merged.update(diff["auto_applied"])
                profile_obj, _ = UserProfile.objects.update_or_create(
                    user=request.user,
                    defaults={"profile_data": merged, "source": "resume_auto"},
                )
                ProfileVersion.objects.create(
                    user=request.user,
                    profile_data=merged,
                    source="resume_auto_apply",
                )
            elif not existing_obj:
                UserProfile.objects.create(
                    user=request.user,
                    profile_data=profile,
                    source="resume_auto",
                )
                ProfileVersion.objects.create(
                    user=request.user,
                    profile_data=profile,
                    source="resume_auto",
                )

            return Response(
                {
                    "job_id": str(job.id),
                    "status": job.status,
                    "profile": profile,
                    "field_confidence": field_confidence,
                    "missing_fields": missing,
                    "low_confidence_fields": low_conf_fields,
                    "follow_up_questions": [],
                    "confidence": confidence,
                    "method": method,
                    "auto_saved": True,
                    "auto_applied": diff["auto_applied"],
                    "conflicts": diff["conflicts"],
                    "unchanged": diff["unchanged"],
                    "required_fields": settings.PROFILE_REQUIRED_FIELDS,
                    "low_confidence_threshold": settings.PROFILE_LOW_CONFIDENCE_THRESHOLD,
                },
                status=status.HTTP_200_OK,
            )
        except Exception as exc:
            err_msg = str(exc)
            if "interpreter shutdown" in err_msg:
                err_msg = "服务正在重载，请稍后重试。"
            job.status = ResumeParseJob.Status.FAILED
            job.error_message = err_msg
            job.extraction_method = "llm"
            job.save(update_fields=["status", "error_message", "extraction_method", "updated_at"])
            return Response({"error": f"解析失败: {err_msg}"}, status=status.HTTP_400_BAD_REQUEST)


class ProfileConfirmView(APIView):
    """用户确认画像后入库。"""

    permission_classes = [IsAuthenticated]

    def post(self, request: Request) -> Response:
        serializer = ProfileConfirmSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        payload = serializer.validated_data

        job_id = payload["job_id"]
        profile = payload["profile"]

        try:
            job = ResumeParseJob.objects.get(id=job_id, user=request.user)
        except ResumeParseJob.DoesNotExist:
            return Response({"error": "任务不存在。"}, status=status.HTTP_404_NOT_FOUND)

        user_profile, _ = UserProfile.objects.update_or_create(
            user=request.user,
            defaults={
                "profile_data": profile,
                "source": "resume_ocr",
            },
        )
        ProfileVersion.objects.create(
            user=request.user,
            profile_data=profile,
            source="resume_ocr",
        )

        job.status = ResumeParseJob.Status.COMPLETED
        job.extracted_profile = profile
        job.field_confidence = _field_confidence_from_profile(profile)
        job.missing_fields = _missing_fields(profile)
        job.save(
            update_fields=["status", "extracted_profile", "field_confidence", "missing_fields", "updated_at"],
        )

        return Response(
            {
                "message": "画像已保存",
                "profile": user_profile.profile_data,
                "missing_fields": job.missing_fields,
                "low_confidence_fields": _low_confidence_fields(job.field_confidence),
                "follow_up_questions": [],
                "required_fields": settings.PROFILE_REQUIRED_FIELDS,
                "low_confidence_threshold": settings.PROFILE_LOW_CONFIDENCE_THRESHOLD,
            },
            status=status.HTTP_200_OK,
        )


class ProfileMeView(APIView):
    """获取当前用户画像。"""

    permission_classes = [IsAuthenticated]

    def get(self, request: Request) -> Response:
        profile = UserProfile.objects.filter(user=request.user).first()
        return Response(
            {
                "profile": profile.profile_data if profile else {},
                "updated_at": profile.updated_at if profile else None,
            },
            status=status.HTTP_200_OK,
        )

    def put(self, request: Request) -> Response:
        serializer = ProfileUpdateSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        payload = serializer.validated_data

        profile_data = payload["profile"]
        source = payload.get("source") or "manual_edit"
        user_profile, _ = UserProfile.objects.update_or_create(
            user=request.user,
            defaults={
                "profile_data": profile_data,
                "source": source,
            },
        )
        ProfileVersion.objects.create(
            user=request.user,
            profile_data=profile_data,
            source=source,
        )
        return Response(
            {
                "message": "画像已更新",
                "profile": user_profile.profile_data,
                "updated_at": user_profile.updated_at,
                "source": source,
            },
            status=status.HTTP_200_OK,
        )


class ProfileVersionsView(APIView):
    """查看当前用户画像历史版本。"""

    permission_classes = [IsAuthenticated]

    def get(self, request: Request) -> Response:
        versions = (
            ProfileVersion.objects.filter(user=request.user)
            .order_by("-created_at")[:20]
        )
        data = [
            {
                "id": v.id,
                "source": v.source,
                "created_at": v.created_at,
                "profile": v.profile_data,
            }
            for v in versions
        ]
        return Response({"versions": data}, status=status.HTTP_200_OK)


class ProfileMyJobsView(APIView):
    """查看当前用户自己的解析任务列表。"""

    permission_classes = [IsAuthenticated]

    def get(self, request: Request) -> Response:
        jobs = (
            ResumeParseJob.objects.filter(user=request.user)
            .order_by("-updated_at")[:30]
        )
        data = [
            {
                "job_id": str(job.id),
                "original_filename": job.original_filename,
                "status": job.status,
                "confidence": job.extraction_confidence,
                "method": job.extraction_method,
                "missing_fields": job.missing_fields,
                "low_confidence_fields": _low_confidence_fields(job.field_confidence),
                "follow_up_questions": [],
                "updated_at": job.updated_at,
                "created_at": job.created_at,
            }
            for job in jobs
        ]
        return Response({"jobs": data}, status=status.HTTP_200_OK)


class AdminProfileJobsView(APIView):
    """管理员查看用户画像解析任务。"""

    permission_classes = [IsAuthenticated]

    def get(self, request: Request) -> Response:
        if _get_role(request) != "admin":
            return Response({"error": "仅管理员可访问。"}, status=status.HTTP_403_FORBIDDEN)

        jobs = (
            ResumeParseJob.objects.select_related("user")
            .order_by("-updated_at")[:100]
        )
        data = [
            {
                "job_id": str(job.id),
                "username": job.user.username,
                "original_filename": job.original_filename,
                "status": job.status,
                "confidence": job.extraction_confidence,
                "method": job.extraction_method,
                "missing_fields": job.missing_fields,
                "updated_at": job.updated_at,
                "created_at": job.created_at,
            }
            for job in jobs
        ]
        return Response({"jobs": data}, status=status.HTTP_200_OK)
