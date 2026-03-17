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
import tempfile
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
    FileUploadResponseSerializer,
    LoginSerializer,
    ProfileConfirmSerializer,
    ProfileUpdateSerializer,
    RegisterSerializer,
)
from chat_api.models import ProfileVersion, ResumeParseJob, UserProfile
from rag_engine.chain import get_rag_runner
from rag_engine.data_pipeline.loaders import load_pdf
from rag_engine.data_pipeline.splitters import split_documents
from rag_engine.vector_store.retriever import VectorRetriever
from rag_engine.config import get_config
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


def _normalize_profile(profile: dict[str, Any]) -> dict[str, Any]:
    """将多段经历字段归一化，并回填摘要字段，便于聊天链路稳定使用。"""
    # 兜底字段存在性
    profile.setdefault("education_history", [])
    profile.setdefault("work_experience", [])
    profile.setdefault("language_tests", [])

    # 回填 education 摘要（优先使用最近一段）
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

    # 回填 language 摘要（按 test_type 取首个）
    for test in profile.get("language_tests", []):
        if not isinstance(test, dict):
            continue
        test_type = str(test.get("test_type", "")).upper()
        score = test.get("score")
        if test_type == "IELTS" and profile.get("ielts") is None:
            profile["ielts"] = score
        elif test_type == "TOEFL" and profile.get("toefl") is None:
            profile["toefl"] = score
        elif test_type == "PTE" and profile.get("pte") is None:
            profile["pte"] = score
        elif test_type == "GRE" and profile.get("gre") is None:
            profile["gre"] = score
        elif test_type == "GMAT" and profile.get("gmat") is None:
            profile["gmat"] = score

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
    """留学申请答疑聊天端点（SSE 流式输出）。

    采用 Server-Sent Events 协议，实时推送处理阶段、思考过程和回答文本。

    **SSE 事件类型**::

        event: status       → {"stage": "...", "message": "🔍 正在分析问题类型…"}
        event: reasoning    → {"content": "1. 分析用户问题…\\n2. …"}
        event: answer       → {"content": "完整回答文本"}
        event: meta         → {"confidence": 0.85, "sources": [...], "session_id": "..."}
        event: done         → {}
        event: error        → {"message": "错误信息"}
    """

    permission_classes = [IsAuthenticated]

    def post(self, request: Request) -> StreamingHttpResponse | Response:
        """处理 POST 请求：执行 RAG 流式问答。"""
        request_id = getattr(request, "request_id", "-")
        # ------ 1. 输入校验 ------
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
        chat_history: list[dict[str, str]] = validated.get("chat_history", [])
        session_id: str = validated.get("session_id") or str(uuid.uuid4())
        profile = UserProfile.objects.filter(user=request.user).first()
        user_profile = profile.profile_data if profile else {}
        logger.info(
            "chat request received | request_id=%s session_id=%s question_len=%d history_turns=%d has_profile=%s",
            request_id,
            session_id,
            len(question),
            len(chat_history),
            bool(user_profile),
        )

        # ------ 2. SSE 事件流生成器 ------
        def event_stream() -> Generator[str, None, None]:
            started = time.perf_counter()
            event_count = 0
            status_count = 0
            has_error = False
            try:
                runner = get_rag_runner()
                for event_type, data in runner.stream(
                    question,
                    chat_history,
                    user_profile=user_profile,
                ):
                    event_count += 1
                    if event_type == "status":
                        status_count += 1
                    # 在 meta 事件中附加 session_id
                    if event_type == "meta":
                        data["session_id"] = session_id
                    yield _format_sse(event_type, data)
            except Exception:
                has_error = True
                logger.exception("RAG 流式执行异常")
                yield _format_sse("error", {"message": "服务器内部错误，请稍后重试。"})
            finally:
                elapsed_ms = (time.perf_counter() - started) * 1000
                logger.info(
                    "chat stream finished | request_id=%s session_id=%s elapsed_ms=%.1f events=%d status_events=%d error=%s",
                    request_id,
                    session_id,
                    elapsed_ms,
                    event_count,
                    status_count,
                    has_error,
                )

        # ------ 3. 返回 SSE 响应 ------
        response = StreamingHttpResponse(
            event_stream(),
            content_type="text/event-stream",
        )
        response["Cache-Control"] = "no-cache"
        response["X-Accel-Buffering"] = "no"  # 禁止 Nginx 缓冲
        return response


# ===========================================================================
# 文档上传
# ===========================================================================

class FileUploadView(APIView):
    """文档上传端点。

    支持上传 PDF 文件，自动完成 加载 → 切分 → 入库 流程。
    """

    parser_classes = [MultiPartParser, FormParser]
    ALLOWED_EXTENSIONS: set[str] = {".pdf"}
    permission_classes = [IsAuthenticated]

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
            with tempfile.NamedTemporaryFile(suffix=suffix, delete=False) as tmp:
                for chunk in uploaded_file.chunks():
                    tmp.write(chunk)
                tmp_path: str = tmp.name

            documents = load_pdf(tmp_path)
            chunks = split_documents(documents)
            logger.info(
                "文件 '%s' 加载完成: %d 页 → %d 块",
                filename, len(documents), len(chunks),
            )

            retriever = VectorRetriever()
            retriever.ingest(chunks)
            retriever.close()

            Path(tmp_path).unlink(missing_ok=True)

            response_data: dict[str, Any] = {
                "message": "文件上传并入库成功",
                "filename": filename,
                "chunk_count": len(chunks),
            }
            out_serializer = FileUploadResponseSerializer(data=response_data)
            out_serializer.is_valid(raise_exception=True)
            logger.info(
                "upload completed | request_id=%s filename=%s chunk_count=%d elapsed_ms=%.1f",
                request_id,
                filename,
                len(chunks),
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

            # 上传新简历时，清理该用户旧的画像与解析任务，避免新旧数据混杂
            old_jobs = list(ResumeParseJob.objects.filter(user=request.user))
            old_filenames = [j.stored_filename for j in old_jobs if j.stored_filename]
            ResumeParseJob.objects.filter(user=request.user).delete()
            UserProfile.objects.filter(user=request.user).delete()
            ProfileVersion.objects.filter(user=request.user).delete()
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

            # 自动落库用户画像，用户仅在必要时补充字段
            UserProfile.objects.update_or_create(
                user=request.user,
                defaults={
                    "profile_data": profile,
                    "source": "resume_auto",
                },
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
                    "needs_user_input": needs_user_input,
                    "auto_saved": True,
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
